# -*- coding: utf-8 -*-
"""沙箱产物：本地磁盘导航 + 预览。

架构
----
产物由 `offline/output_worker.py` 的 `_consume_artifacts` **全量预下载**到
`OUTPUT_CACHE/<batch>/<leaf>/`（与 deep 详情同一个 task 目录，见
`src/offline_analysis._cache_subdir_for`）。本模块只读本地磁盘，**读路径零 obsutil 调用**。

与上一版的区别：不再有「按层 ls + TTL + 单飞 + 失败退避」这套缓存。实测下来：
  - 目录视图根层只有 4 个目录、0 个文件，用户以为坏了；
  - 每次展开都打一次 obsutil，递归整 task 2~65 秒（OBS 长尾波动大）；
  - 缓存层复杂度远大于收益。
全量下载后本地遍历是毫秒级，且同一份数据同时满足「工作区 tab」和「会话详情」。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from difflib import SequenceMatcher
from itertools import accumulate, zip_longest
from typing import Optional

from ..core.config import settings

# 单文件读取上限：超过只读尾部，防超大 jsonl 拖垮进程
TEXT_MAX_BYTES = 20 * 1024 * 1024
# LibreOffice 转换超时
SOFFICE_TIMEOUT = 180

# 交付件格式分类。前端 utils/artifacts.js 的 GROUP_RULES / previewKindOf 必须与此保持一致，
# 否则会出现「后端按文本返回、前端当二进制处理」之类的错配。
#
# 需要 LibreOffice 转 PDF 才能预览的（缺少 soffice 时降级为仅下载）：
_OFFICE_EXTS = {
    ".pptx", ".ppt", ".ppsx", ".pps",        # PowerPoint
    ".docx", ".doc", ".rtf", ".odt",         # Word
    ".xlsx", ".xls", ".xlsm", ".ods",         # Excel
    # 注意：csv/tsv 不在这里。它们是纯文本，前端用表格渲染器直接读，
    # 拖进 LibreOffice 只会多花几十秒且丢精度。
}
# 浏览器原生可渲染的：
_HTML_EXTS = {".html", ".htm", ".xhtml"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
               ".bmp", ".ico", ".tiff", ".avif"}
# 纯文本直读：
_TEXT_EXTS = {".txt", ".log", ".md", ".markdown", ".json", ".jsonl", ".ndjson",
              ".yaml", ".yml", ".xml", ".toml", ".ini", ".conf", ".cfg",
              ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".sh", ".bash",
              ".sql", ".java", ".go", ".rs", ".c", ".h", ".cpp", ".css", ".scss",
              ".tsv", ".env", ".gitignore", ".dockerfile"}
# PDF 单独一类（浏览器内置阅读器，无需转换）
_PDF_EXTS = {".pdf"}

# 不是沙箱交付件的目录，遍历时必须跳过：
#   _pdf/ = LibreOffice 转换结果缓存（平台生成的中间产物）
#   .git/ = 沙箱 agent 的版本库元数据（objects/refs 下大量空目录，纯粹拖慢遍历）
_INTERNAL_DIRS = {"_pdf", ".git"}


# ── 路径与安全 ──────────────────────────────────────────────────────────────

def cache_root() -> str:
    """产物缓存根 = OUTPUT_CACHE（与 worker 的 origin 必须解析成同一个绝对路径）。

    解析基准必须与 worker 一致：offline_analysis._load_env_cache_dir 对相对路径是
    **基于 platform/ 解析**的。这里若用 abspath（跟进程 CWD），uvicorn 不从 platform/
    启动时两边就指向不同目录 —— 症状是文件明明在盘上，/tree 却恒返回
    「该 task 尚未下载到本地」，且没有任何报错可查。
    """
    root = settings.OUTPUT_CACHE
    if not os.path.isabs(root):
        # platform/ 目录 = api/services -> api -> platform
        platform_dir = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        root = os.path.join(platform_dir, root)
    root = os.path.normpath(root)
    os.makedirs(root, exist_ok=True)
    return root


def clean_rel(key: str) -> str:
    """把 task 内相对路径规整成安全的相对路径；非法抛 ValueError。

    拒绝 `..`、反斜杠（windows 沙箱产出的 key 可能用反斜杠）、NUL、超长段。
    """
    if not isinstance(key, str) or not key:
        raise ValueError("空路径")
    if key.startswith("/") or "\\" in key or "\x00" in key:
        raise ValueError("非法路径")
    parts = [p for p in key.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError("非法路径")
    if any(len(p.encode("utf-8")) > 255 for p in parts):
        raise ValueError("路径段过长")
    return "/".join(parts)


def safe_join(root: str, rel: str) -> str:
    """root 下拼 rel 并做 realpath 包含性校验（防 ../ 穿越与软链出逃）。"""
    target = os.path.realpath(os.path.join(root, *rel.split("/")))
    real_root = os.path.realpath(root)
    if not (target == real_root or target.startswith(real_root + os.sep)):
        raise ValueError("路径越界")
    return target


def task_local_dir(cache_subdir: str) -> str:
    """某个 task 的本地目录（绝对路径）。

    cache_subdir 由调用方用 `_cache_subdir_for(task_obs)` 算好（如
    `frontend_1023_1143/task_175`），这里只做拼接与包含性校验。
    """
    rel = clean_rel(cache_subdir)
    return safe_join(cache_root(), rel)


def is_downloaded(cache_subdir: str) -> bool:
    try:
        return os.path.isdir(task_local_dir(cache_subdir))
    except ValueError:
        return False


# ── 本地目录树 ──────────────────────────────────────────────────────────────

def _fmt_size(n: int) -> int:
    return int(n)


def walk_tree(root: str, rel_prefix: str = "", max_entries: int = 20000) -> list[dict]:
    """递归遍历本地目录，返回扁平文件列表（不含目录）。

    每项 {rel, name, size, mtime}，rel 是相对 root 的路径。目录结构由前端从 rel 推导。

    `_pdf/` 是 LibreOffice 转换的中间产物目录，`.git/` 是沙箱 agent 的版本库元数据，
    都不是沙箱产出的交付件，必须跳过。
    """
    out, _truncated = walk_tree_limited(root, max_entries)
    return out


def walk_tree_limited(root: str, max_entries: int = 20000,
                      time_budget: float = 20.0) -> tuple[list[dict], bool]:
    """同 walk_tree，额外返回「是否被截断」，并带墙钟上限。

    目录在 NFS 上，单个 task 实测可达 3.3 万文件；遍历期间必须能主动放弃，
    否则调用方（接口）会长时间占住。截断必须显式告诉前端，不能静默少列文件。
    """
    out: list[dict] = []
    root = os.path.realpath(root)
    started = time.monotonic()
    for dirpath, dirnames, filenames in os.walk(root):
        # 原地过滤：os.walk 会尊重这个修改
        dirnames[:] = sorted(d for d in dirnames if d not in _INTERNAL_DIRS)
        for fn in sorted(filenames):
            full = os.path.join(dirpath, fn)
            try:
                st = os.stat(full)
            except OSError:
                continue
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            out.append({
                "rel": rel,
                "name": fn,
                "size": _fmt_size(st.st_size),
                "mtime": st.st_mtime,
            })
            if len(out) >= max_entries:
                return out, True
        if time.monotonic() - started > time_budget:
            return out, True
    return out, False


def list_subdirs(root: str) -> list[str]:
    """root 下的直接子目录名（用于列出实例的 task 目录）。"""
    try:
        with os.scandir(root) as it:
            return sorted(e.name for e in it if e.is_dir(follow_symlinks=False))
    except OSError:
        return []


# ── 文本读取 ────────────────────────────────────────────────────────────────

def read_text_slice(path: str, offset: int = 0, limit: int = 200_000) -> dict:
    """按【字符】分页读取文本（与 logs.py obs-view 的语义一致）。

    按字符而非按行：trajectory.jsonl / models.json 这类文件行数很少但单行十几万字符，
    按行分页拆不开，前端渲染整坨超长单行会卡死。
    """
    size = os.path.getsize(path)
    truncated_file = size > TEXT_MAX_BYTES
    with open(path, "rb") as f:
        if truncated_file:
            f.seek(size - TEXT_MAX_BYTES)
        data = f.read()
    text = data.decode("utf-8", "replace")

    total = len(text)
    offset = max(0, min(offset, total))
    chunk = text[offset:offset + limit]
    return {
        "text": chunk,
        "offset": offset,
        "next_offset": offset + len(chunk),
        "has_more": offset + len(chunk) < total,
        "total_chars": total,
        "truncated_file": truncated_file,
    }


# ── 网关日志（llm_proxy_lite）压缩机 ────────────────────────────────────────
# 网关 data/*.jsonl 每行都是带完整上下文（messages、tools、SSE chunks）的一次请求，
# 长会话单行可达 1MB+（内联 base64 图片 + 多轮 tool 结果）。原样返回前端会撞
# CONTENT_MAX_CHARS（200 万字符）被截半行 → JSON 解析失败 → 后半段请求退化成「仅索引」。
# 这里在内存里读全量并做字段级瘦身：图片换成指向 /gateway/image 的定位标记，
# 超长字符串保留头尾并注明省略字数；返回结构化的行，不再走 read_text_slice。

GATEWAY_DATA_RE = re.compile(r"^logs_proxy/traj/data/([^/]+)\.jsonl$")
GATEWAY_INDEX_REL = "logs_proxy/traj/index.jsonl"
GATEWAY_TEXT_LIMIT = 1000
GATEWAY_TEXT_TAIL = 200
GATEWAY_ROW_MAX_CHARS = 8 * 1024 * 1024


def _is_image_data_uri(s) -> bool:
    return isinstance(s, str) and s.startswith("data:image/") and ";base64," in s[:120]


def _image_marker(uri: str, row_idx: int, msg_idx, block_idx) -> dict:
    mime = uri[5:uri.index(";base64,")]
    payload = uri.split(",", 1)[1] if "," in uri else ""
    return {"__gateway_image__": {
        "chars": len(uri),
        "bytes": len(payload) * 3 // 4,
        "mime": mime,
        "sha": hashlib.sha1(uri.encode("utf-8", "replace")).hexdigest()[:12],
        "row": row_idx,
        "msg": msg_idx,
        "block": block_idx,
    }}


def compact_gateway_row(row: dict, row_idx: int = 0,
                        text_limit: int = GATEWAY_TEXT_LIMIT) -> tuple[dict, dict]:
    """字段级瘦身一行网关正文（返回 (新行, 统计)）。"""
    stats = {"compacted_fields": 0, "removed_chars": 0, "images": 0}

    def clip(s: str) -> str:
        n = len(s) - text_limit - GATEWAY_TEXT_TAIL
        stats["compacted_fields"] += 1
        stats["removed_chars"] += n
        return (s[:text_limit] + f"…[已省略 {n} 字符]…" + s[-GATEWAY_TEXT_TAIL:])

    def walk(v, path: tuple):
        if _is_image_data_uri(v):
            msg_idx = block_idx = None
            if "messages" in path:
                mi = path.index("messages")
                if mi + 1 < len(path) and isinstance(path[mi + 1], int):
                    msg_idx = path[mi + 1]
                if mi + 2 < len(path) and path[mi + 2] == "content" \
                        and mi + 3 < len(path) and isinstance(path[mi + 3], int):
                    block_idx = path[mi + 3]
            stats["images"] += 1
            stats["compacted_fields"] += 1
            stats["removed_chars"] += len(v)
            return _image_marker(v, row_idx, msg_idx, block_idx)
        if isinstance(v, str):
            return clip(v) if len(v) > text_limit + GATEWAY_TEXT_TAIL else v
        if isinstance(v, list):
            return [walk(x, path + (i,)) for i, x in enumerate(v)]
        if isinstance(v, dict):
            # req.tools 的定义本身有语义、体积也不大，整段不裁
            if path and path[-1] == "tools":
                return v
            return {k: walk(val, path + (k,)) for k, val in v.items()}
        return v

    return walk(row, ()), stats


def list_gateway_files(task_dir: str) -> list[str]:
    """task 目录下网关候选文件（索引 + 各小时 data），按 rel 排序。"""
    out = []
    try:
        if os.path.isfile(os.path.join(task_dir, *GATEWAY_INDEX_REL.split("/"))):
            out.append(GATEWAY_INDEX_REL)
        data_dir = os.path.join(task_dir, "logs_proxy", "traj", "data")
        for name in sorted(os.listdir(data_dir)):
            rel = f"logs_proxy/traj/data/{name}"
            if GATEWAY_DATA_RE.match(rel) and os.path.isfile(os.path.join(data_dir, name)):
                out.append(rel)
    except OSError:
        pass
    return out


def read_gateway_file(path: str, rel: str, row_offset: int = 0,
                      text_limit: int = GATEWAY_TEXT_LIMIT,
                      max_chars: int = GATEWAY_ROW_MAX_CHARS,
                      compact: bool = True) -> dict:
    """读一个网关 JSONL 文件，逐行解析（可选压缩），超大时按行分页。"""
    size = os.path.getsize(path)
    truncated_file = size > TEXT_MAX_BYTES
    with open(path, "rb") as f:
        if truncated_file:
            # 只取尾部；丢掉第一段半行，避免解析到半个 JSON
            f.seek(size - TEXT_MAX_BYTES)
            data = f.read().split(b"\n", 1)[1]
        else:
            data = f.read()
    text = data.decode("utf-8", "replace")

    total_lines = 0
    bad_lines = 0
    rows = []
    used = 0
    next_offset = None
    stats = {"compacted_fields": 0, "removed_chars": 0, "images": 0}
    for line in text.splitlines():
        if not line.strip():
            continue
        idx = total_lines
        total_lines += 1
        if idx < row_offset:
            continue
        try:
            row = json.loads(line)
        except Exception:
            bad_lines += 1
            continue
        if not isinstance(row, dict):
            bad_lines += 1
            continue
        if compact:
            row, st = compact_gateway_row(row, idx, text_limit)
            for k in stats:
                stats[k] += st[k]
        n = len(json.dumps(row, ensure_ascii=False)) if compact else len(line)
        if rows and used + n > max_chars:
            next_offset = idx
            break
        rows.append(row)
        used += n
    return {
        "rel": rel,
        "size": size,
        "total_lines": total_lines,
        "rows": rows,
        "bad_lines": bad_lines,
        "truncated_file": truncated_file,
        "next_row": next_offset,
        "stats": stats,
    }


def gateway_image_bytes(path: str, row_idx: int, msg_idx: int, block_idx: int) -> tuple[str, bytes]:
    """从网关 data 文件里按 (row, msg, block) 取回内联图片的原始字节。"""
    with open(path, "rb") as f:
        for i, raw in enumerate(f):
            if i != row_idx:
                continue
            row = json.loads(raw.decode("utf-8", "replace"))
            blocks = row.get("req", {}).get("messages", [])
            if not (0 <= msg_idx < len(blocks)):
                raise KeyError("message 不存在")
            content = blocks[msg_idx].get("content")
            if not isinstance(content, list) or not (0 <= block_idx < len(content)):
                raise KeyError("block 不存在")
            blk = content[block_idx]
            uri = ""
            if isinstance(blk, dict):
                if blk.get("type") == "image_url":
                    iu = blk.get("image_url")
                    uri = iu.get("url", "") if isinstance(iu, dict) else str(iu or "")
                elif blk.get("type") == "image":
                    src = blk.get("source") if isinstance(blk.get("source"), dict) else {}
                    uri = src.get("data") or blk.get("data") or ""
                    if uri and not uri.startswith("data:") and src.get("media_type"):
                        uri = f"data:{src['media_type']};base64,{uri}"
            if not _is_image_data_uri(uri):
                raise KeyError("该 block 不是内联图片")
            header, payload = uri.split(",", 1)
            return header[len("data:"):].split(";", 1)[0] or "application/octet-stream", \
                base64.b64decode(payload)
    raise KeyError("row 不存在")


# ── PanguML 交付物（logs/panguml/converted*.jsonl）────────────────────────
# 与网关同一思路：窗口行 = 完整上下文，内联 base64 图片 / 长字符串会让单行
# 轻松超过 /content 的 2M 字符上限，前端按行切会被切半行 → JSON.parse 失败，
# 表现为「无法读取 xxx 第 1 行，已跳过」。这里读全量、逐行解析并做字段级
# 瘦身（图片换定位标记，超长字符串保留头尾），压缩后仍超响应体时按行续拉；
# 原图由 /pangu/image 按 (row, msg, block) 取回。

PANGU_NAME_RE = re.compile(
    r"^converted(?:_(?:fold|l1|truncated))?(?:_with_eval)?\.jsonl$", re.I)
PANGU_JSONL_RE = re.compile(
    r"(^|/)logs/panguml/(?:rules/[^/]+/)?converted(?:_(?:fold|l1|truncated))?"
    r"(?:_with_eval)?\.jsonl$", re.I)
PANGU_TEXT_LIMIT = 1000
PANGU_TEXT_TAIL = 200
PANGU_ROW_MAX_CHARS = 8 * 1024 * 1024
# 单个窗口文件超过这个大小只读尾部并丢第一段半行（与网关一致，但阈值放宽：
# fold 文件本身就是几十 MB 的完整上下文）
PANGU_FILE_MAX_BYTES = 128 * 1024 * 1024


def is_pangu_jsonl(rel: str) -> bool:
    r = clean_rel(rel)
    return bool(PANGU_JSONL_RE.search(r)) or bool(PANGU_NAME_RE.match(r.rsplit("/", 1)[-1]))


def _pangu_msg_block(path: tuple):
    msg_idx = block_idx = None
    if "messages" in path:
        mi = path.index("messages")
        if mi + 1 < len(path) and isinstance(path[mi + 1], int):
            msg_idx = path[mi + 1]
        if mi + 2 < len(path) and path[mi + 2] == "content" \
                and mi + 3 < len(path) and isinstance(path[mi + 3], int):
            block_idx = path[mi + 3]
    return msg_idx, block_idx


def _pangu_image_marker(mime: str, payload: str, row_idx: int,
                        msg_idx, block_idx) -> dict:
    return {"__pangu_image__": {
        "chars": len(payload),
        "bytes": len(payload) * 3 // 4,
        "mime": mime,
        "sha": hashlib.sha1(payload.encode("utf-8", "replace")).hexdigest()[:12],
        "row": row_idx,
        "msg": msg_idx,
        "block": block_idx,
    }}


def _pangu_image_part(v: dict, row_idx: int, msg_idx, block_idx):
    """识别一个图片 part，返回定位标记；不是内联图片返回 None。"""
    typ = v.get("type")
    uri = ""
    if typ in ("image_url", "input_image"):
        iu = v.get("image_url") if "image_url" in v else v.get("url")
        if isinstance(iu, dict):
            iu = iu.get("url")
        if isinstance(iu, str):
            uri = iu
    elif typ == "image":
        src = v.get("source") if isinstance(v.get("source"), dict) else None
        if src and isinstance(src.get("data"), str):
            mime = src.get("media_type") or src.get("mime_type") or "image/png"
            data = src["data"]
            if data.startswith("data:"):
                uri = data
            else:
                return _pangu_image_marker(mime, data, row_idx, msg_idx, block_idx)
        elif isinstance(v.get("data"), str):
            data = v["data"]
            if data.startswith("data:"):
                uri = data
            else:
                mime = v.get("media_type") or v.get("mime_type") or "image/png"
                return _pangu_image_marker(mime, data, row_idx, msg_idx, block_idx)
        elif isinstance(v.get("url"), str):
            uri = v["url"]
    if _is_image_data_uri(uri):
        mime = uri[5:uri.index(";base64,")]
        payload = uri.split(",", 1)[1] if "," in uri else ""
        return _pangu_image_marker(mime, payload, row_idx, msg_idx, block_idx)
    return None


def compact_pangu_row(row: dict, row_idx: int = 0,
                      text_limit: int = PANGU_TEXT_LIMIT) -> tuple[dict, dict]:
    """字段级瘦身一行 PanguML 窗口（返回 (新行, 统计)）。"""
    stats = {"compacted_fields": 0, "removed_chars": 0, "images": 0}

    def clip(s: str) -> str:
        n = len(s) - text_limit - PANGU_TEXT_TAIL
        stats["compacted_fields"] += 1
        stats["removed_chars"] += n
        return s[:text_limit] + f"…[已省略 {n} 字符]…" + s[-PANGU_TEXT_TAIL:]

    def walk(v, path: tuple):
        if _is_image_data_uri(v):
            msg_idx, block_idx = _pangu_msg_block(path)
            stats["images"] += 1
            stats["compacted_fields"] += 1
            stats["removed_chars"] += len(v)
            payload = v.split(",", 1)[1] if "," in v else ""
            mime = v[5:v.index(";base64,")]
            return _pangu_image_marker(mime, payload, row_idx, msg_idx, block_idx)
        if isinstance(v, str):
            return clip(v) if len(v) > text_limit + PANGU_TEXT_TAIL else v
        if isinstance(v, list):
            return [walk(x, path + (i,)) for i, x in enumerate(v)]
        if isinstance(v, dict):
            if path and path[-1] == "tools":
                return v
            msg_idx, block_idx = _pangu_msg_block(path)
            marker = _pangu_image_part(v, row_idx, msg_idx, block_idx)
            if marker is not None:
                stats["images"] += 1
                stats["compacted_fields"] += 1
                stats["removed_chars"] += len(json.dumps(v, ensure_ascii=False))
                return marker
            return {k: walk(val, path + (k,)) for k, val in v.items()}
        return v

    return walk(row, ()), stats


def read_pangu_file(path: str, rel: str, row_offset: int = 0,
                    text_limit: int = PANGU_TEXT_LIMIT,
                    max_chars: int = PANGU_ROW_MAX_CHARS,
                    compact: bool = True) -> dict:
    """读一个 PanguML converted*.jsonl，逐行解析（可选压缩），超大时按行分页。"""
    size = os.path.getsize(path)
    truncated_file = size > PANGU_FILE_MAX_BYTES
    with open(path, "rb") as f:
        if truncated_file:
            # 只取尾部；丢掉第一段半行，避免解析到半个 JSON
            f.seek(size - PANGU_FILE_MAX_BYTES)
            data = f.read().split(b"\n", 1)[1]
        else:
            data = f.read()
    text = data.decode("utf-8", "replace")

    total_lines = 0
    bad_lines = 0
    rows = []
    used = 0
    next_offset = None
    stats = {"compacted_fields": 0, "removed_chars": 0, "images": 0}
    for line in text.splitlines():
        if not line.strip():
            continue
        idx = total_lines
        total_lines += 1
        if idx < row_offset:
            continue
        try:
            row = json.loads(line)
        except Exception:
            bad_lines += 1
            continue
        if not isinstance(row, dict):
            bad_lines += 1
            continue
        if compact:
            row, st = compact_pangu_row(row, idx, text_limit)
            for k in stats:
                stats[k] += st[k]
        n = len(json.dumps(row, ensure_ascii=False)) if compact else len(line)
        if rows and used + n > max_chars:
            next_offset = idx
            break
        rows.append(row)
        used += n
    return {
        "rel": rel,
        "size": size,
        "total_lines": total_lines,
        "rows": rows,
        "bad_lines": bad_lines,
        "truncated_file": truncated_file,
        "next_row": next_offset,
        "stats": stats,
    }


PANGU_SEGMENT_RE = re.compile(r"(^|/)sft_segments/\d+\.json$", re.I)


def is_pangu_json(rel: str) -> bool:
    """分段 SFT 单文件（sft_segments/<n>.json）：单个 JSON 对象，非 JSONL。"""
    return bool(PANGU_SEGMENT_RE.search(clean_rel(rel)))


def read_pangu_json(path: str, rel: str,
                    text_limit: Optional[int] = PANGU_TEXT_LIMIT) -> dict:
    """读一个分段 SFT JSON，做与窗口行相同的字段级瘦身（图片换定位标记）。"""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        raw = f.read()
    row = json.loads(raw.decode("utf-8", "replace").lstrip("\ufeff"))
    if not isinstance(row, dict):
        raise ValueError("不是 JSON 对象")
    row, stats = compact_pangu_row(row, 0, size if text_limit is None else text_limit)
    return {"rel": rel, "size": size, "row": row, "truncated_file": False,
            "stats": stats}


def read_pangu_diff(before: str, after: str, native=False, jiuwen=False) -> dict:
    """只替换内联图片，按原文比较后再截取变化附近的上下文。"""
    a, b = (read_pangu_json(p, "", None)["row"] for p in (before, after))
    for row in (a, b):
        start, messages = row.get("target_start_index"), row.get("messages")
        if not (isinstance(start, int) and isinstance(messages, list) and 0 <= start < len(messages)
                and messages[start].get("role") == "assistant"):
            raise ValueError("分段训练起点无效，无法定位历史")
    old, history = a["messages"], b["messages"][:b["target_start_index"]]
    diffs = []
    result = {"previous": len(old), "history": len(history), "diffs": diffs,
              "replies": sum(m["role"] == "assistant" for m in b["messages"][len(history):])}
    if native:
        ids, kept = ({m["tool_call_id"] for m in seq if m.get("tool_call_id")} for seq in (old, history))
        result["note"] = f"框架记录了压缩事件，上一段 {len(ids)} 个工具结果中有 {len(ids & kept)} 个调用 ID 再次出现。"
        return result

    # 旧产物的 window_break 可能只记录了提醒移位。先对齐，再检查整个历史前缀。
    pos = a["target_start_index"] - 1
    if (jiuwen and 0 <= pos < len(history) - 1 and history[pos]["role"] == "assistant" and all(
            m["role"] == "user" and isinstance(m.get("content"), str)
            and m["content"].startswith("<system-reminder>") and m["content"].rstrip().endswith("</system-reminder>")
            for m in (old[pos], history[-1]))):
        history.insert(pos, history.pop())

    def add(label, left, right):
        if left == right:
            return
        x, y = ("" if v is None else v if isinstance(v, str)
                else json.dumps(v, ensure_ascii=False, indent=2, sort_keys=True) for v in (left, right))
        lines = [s.splitlines(keepends=True) for s in (x, y)]
        a_pos, b_pos = (list(accumulate(map(len, group), initial=0)) for group in lines)
        for op, i, j, k, l in SequenceMatcher(None, *lines).get_opcodes():
            if op == "equal":
                continue
            if len(diffs) >= 100:
                result["note"] = "仅展示前 100 处差异。"
                return
            i, j, k, l = a_pos[i], a_pos[j], b_pos[k], b_pos[l]
            while i < j and k < l and x[i] == y[k]:
                i, k = i + 1, k + 1
            while i < j and k < l and x[j-1] == y[l-1]:
                j, l = j - 1, l - 1
            sides = []
            for s, start, end in ((x, i, j), (y, k, l)):
                changed = s[start:end]
                sides.append({"length": len(s), "offset": start,
                              "prefix": ("…" if start > 80 else "") + s[max(0, start-80):start],
                              "change": changed if len(changed) <= 600 else changed[:300] + " … " + changed[-300:],
                              "suffix": s[end:end+80] + ("…" if end+80 < len(s) else "")})
            diffs.append({"label": label, "sides": sides})

    add("工具定义", a.get("tools"), b.get("tools"))
    results = {m["tool_call_id"]: m for m in history if m.get("tool_call_id")}
    for i, m in enumerate(old):
        n = history[i] if i < len(history) else {}
        if m.get("tool_call_id"):
            n = results.get(m["tool_call_id"], {})
        if m == n and not m.get("tool_calls"):
            continue
        title = f"历史第 {i+1} 条 · "
        if m["role"] != n.get("role"):
            add(title + "消息", m, n or None)
            continue
        role = m["role"]
        x, y = m.get("content"), n.get("content")
        field = {"system": "系统提示词", "tool": "工具结果"}.get(role, "正文")
        if isinstance(x, list) or isinstance(y, list):
            x, y = ("\n".join(f'[图片 {p["__pangu_image__"]["sha"]}]' if "__pangu_image__" in p
                              else p.get("text", str(p)) for p in v) if isinstance(v, list) else v for v in (x, y))
            omitted = "[image omitted: request budget]"
            field = "图片因请求预算被省略" if y.count(omitted) > x.count(omitted) else "图片与正文"
        elif jiuwen and i == pos and role == "user" and x.startswith("<system-reminder>"):
            field = "系统提醒"
        add(title + field, x, y)
        add(title + "思考内容", m.get("reasoning_content"), n.get("reasoning_content"))
        for num, (u, v) in enumerate(zip_longest(m.get("tool_calls", []), n.get("tool_calls", [])), 1):
            f, g = ((c or {}).get("function") for c in (u, v))
            if not f or not g or f["name"] != g["name"] or f.get("namespace") != g.get("namespace"):
                add(title + "工具调用", u, v)
                continue
            if isinstance(f["arguments"], str) and f["arguments"] == g["arguments"]:
                continue
            args, replay = (json.loads(t["arguments"]) if isinstance(t["arguments"], str)
                            else t["arguments"] for t in (f, g))
            for key in sorted(args.keys() | replay.keys()):
                # 保留 JSON 类型，缺失字段与 null、空字符串分开显示。
                left, right = (json.dumps(t[key], ensure_ascii=False, sort_keys=True) if key in t else "字段缺失"
                               for t in (args, replay))
                add(f'{title}{f["name"]} #{num} · {key}', left, right)
    for m in history[len(old):]:
        if m["role"] == "assistant":
            add("新增历史回复", None, m)
    if not diffs:
        result["note"] = "对齐历史后，未发现正文、思考、工具或图片变化。"
    return result


def pangu_image_bytes(path: str, row_idx: int, msg_idx: int,
                      block_idx: int) -> tuple[str, bytes]:
    """从 PanguML converted 文件按 (row, msg, block) 取回内联图片原始字节。"""
    if path.lower().endswith(".json"):
        with open(path, "rb") as f:
            row = json.loads(f.read().decode("utf-8", "replace").lstrip("\ufeff"))
        return _pangu_row_image(row, msg_idx, block_idx)
    with open(path, "rb") as f:
        seen = -1
        for raw in f:
            line = raw.decode("utf-8", "replace")
            if not line.strip():
                continue
            seen += 1
            if seen != row_idx:
                continue
            row = json.loads(line)
            return _pangu_row_image(row, msg_idx, block_idx)
    raise KeyError("row 不存在")


def _pangu_row_image(row: dict, msg_idx: int, block_idx: int) -> tuple[str, bytes]:
    messages = row.get("messages")
    if not isinstance(messages, list) or not (0 <= msg_idx < len(messages)):
        raise KeyError("message 不存在")
    content = messages[msg_idx].get("content") \
        if isinstance(messages[msg_idx], dict) else None
    if not isinstance(content, list) or not (0 <= block_idx < len(content)):
        raise KeyError("block 不存在")
    blk = content[block_idx]
    uri = ""
    if isinstance(blk, dict):
        typ = blk.get("type")
        if typ in ("image_url", "input_image"):
            iu = blk.get("image_url") if "image_url" in blk else blk.get("url")
            uri = iu.get("url", "") if isinstance(iu, dict) else str(iu or "")
        elif typ == "image":
            src = blk.get("source") if isinstance(blk.get("source"), dict) else {}
            data = src.get("data") or blk.get("data") or ""
            if data and not str(data).startswith("data:"):
                mime = src.get("media_type") or src.get("mime_type") \
                    or blk.get("media_type") or "image/png"
                return mime, base64.b64decode(data)
            uri = data or blk.get("url") or ""
    if not _is_image_data_uri(uri):
        raise KeyError("该 block 不是内联图片")
    header, payload = uri.split(",", 1)
    return header[len("data:"):].split(";", 1)[0] or "application/octet-stream", \
        base64.b64decode(payload)


# ── 类型判定 ────────────────────────────────────────────────────────────────

def ext_of(name: str) -> str:
    return os.path.splitext(name or "")[1].lower()


def media_type(name: str) -> tuple[str, bool]:
    """返回 (MIME, 是否允许内联)。html/svg 内联时由路由加 CSP sandbox。

    判定顺序很重要：csv/tsv 既是「表格」也是「纯文本」，这里按**纯文本**返回，
    前端用表格渲染器展示（不需要 LibreOffice）。
    """
    ext = ext_of(name)
    if ext in _HTML_EXTS:
        return "text/html; charset=utf-8", True
    if ext == ".svg":
        return "image/svg+xml", True
    if ext in (".jpg", ".jpeg"):
        return "image/jpeg", True
    if ext in _PDF_EXTS:
        return "application/pdf", True
    # 纯文本优先于 office：csv/tsv 不走 LibreOffice
    if ext in _TEXT_EXTS or ext in (".csv", ".tsv"):
        return "text/plain; charset=utf-8", True
    if ext in _IMAGE_EXTS:
        mime = {".tiff": "image/tiff", ".avif": "image/avif"}.get(
            ext, f"image/{ext.lstrip('.')}")
        return mime, True
    return "application/octet-stream", False


def is_office(name: str) -> bool:
    return ext_of(name) in _OFFICE_EXTS


def soffice_available() -> bool:
    return bool(shutil.which(settings.SOFFICE_PATH))


_PDF_NAME = re.compile(r"[^\w.\-]+")
# 指纹只取首尾各 64KB：office 文件动辄几十 MB，整文件哈希会把 /pdf 的耗时
# 从「毫秒」抬到「秒级」，而交付件是整体重写的，首尾都变才说明内容变了。
_FP_CHUNK = 64 * 1024


def pdf_cache_path(task_dir: str, rel: str) -> str:
    """office 文件对应的 PDF 缓存路径（放在 task 目录下的 _pdf/ 子目录）。

    名字 = rel 的 sha1 前 16 位 + 净化后的 basename。只用压平后的路径做键会撞车
    （`a b/x.pptx` 与 `a_b/x.pptx` 压平后完全相同，会互相覆盖成别人的内容），
    加哈希才能保证一文件一缓存。
    """
    base = rel.rsplit("/", 1)[-1]
    digest = hashlib.sha1(rel.encode("utf-8")).hexdigest()[:16]
    return os.path.join(task_dir, "_pdf", f"{digest}_{_PDF_NAME.sub('_', base)}.pdf")


def _fingerprint(path: str) -> dict:
    """源文件的内容指纹：大小 + 首尾块 sha1。

    用来判断缓存是否还有效。**不能用 mtime**：worker 的 `obsutil cp -r -f`
    重新下载会重写源文件（内容一字未变、mtime 变成最新），只看 mtime 的话
    每次重下都会把整库 PDF 缓存作废、逐页重跑 soffice。
    """
    size = os.path.getsize(path)
    h = hashlib.sha1()
    with open(path, "rb") as f:
        head = f.read(_FP_CHUNK)
        h.update(head)
        if size > _FP_CHUNK:
            f.seek(max(size - _FP_CHUNK, _FP_CHUNK))
            h.update(f.read(_FP_CHUNK))
    return {"size": size, "sha1": h.hexdigest()}


def _meta_path(pdf: str) -> str:
    return pdf + ".meta.json"


def _pdf_is_fresh(pdf: str, src: str) -> bool:
    """PDF 非空、且 sidecar 记录的源文件指纹与当前源文件一致，才算有效缓存。

    校验大小是必须的：NFSv3 上不能 rename，缓存只能原地覆盖写，
    覆盖过程中崩溃会留下一个**半截文件**，光看 sidecar 会把它当成有效缓存
    一直返回。sidecar 缺失（老缓存 / 手删）一律视为不新鲜，重转一次即可。
    """
    try:
        if os.path.getsize(pdf) < 1024:      # 正常 PDF 不会小于 1KB
            return False
        with open(_meta_path(pdf), "r", encoding="utf-8") as f:
            meta = json.load(f)
        return meta.get("src") == _fingerprint(src)
    except (OSError, ValueError):
        return False


# 同文件并发的请求只转换一次。uvicorn 开了 4 个 worker，进程间的去重做不到
# （NFSv3 上 flock 语义不可靠），但单进程内把重复的 soffice 挡掉已经能消掉
# 绝大多数「用户狂点同一个文件」的场景。
_PDF_LOCKS: dict[str, threading.Lock] = {}
_PDF_LOCKS_MAX = 256


def _lock_for(key: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _PDF_LOCKS.get(key)
        if lock is None:
            if len(_PDF_LOCKS) >= _PDF_LOCKS_MAX:
                # 只在空闲锁里回收，避免把正在转换的那个锁丢掉
                for k in [k for k, v in _PDF_LOCKS.items() if not v.locked()]:
                    _PDF_LOCKS.pop(k, None)
                    if len(_PDF_LOCKS) < _PDF_LOCKS_MAX:
                        break
            lock = _PDF_LOCKS.setdefault(key, threading.Lock())
        return lock


_LOCKS_GUARD = threading.Lock()


def ensure_pdf(task_dir: str, rel: str) -> str:
    """把 office 文件转成 PDF 并缓存，返回 PDF 绝对路径（同步实现，调用方放线程池）。

    跨进程隔离：每次调用带独立 `-env:UserInstallation` profile，否则多个 uvicorn
    worker 各自开的 soffice 会共享 ~/.config/libreoffice 的 profile 锁而互相挂死。
    杀进程用进程组（真正干活的子进程是 soffice.bin）。
    """
    if not soffice_available():
        raise RuntimeError("未安装 LibreOffice，无法转换预览，请下载后查看")

    src = safe_join(task_dir, rel)
    if not os.path.isfile(src):
        raise FileNotFoundError(rel)

    pdf = pdf_cache_path(task_dir, rel)
    if os.path.isfile(pdf) and _pdf_is_fresh(pdf, src):
        return pdf

    os.makedirs(os.path.dirname(pdf), exist_ok=True)
    fingerprint = _fingerprint(src)
    with _lock_for(pdf):
        # 排队期间别人可能已经转完了，进锁后再查一次缓存
        if os.path.isfile(pdf) and _pdf_is_fresh(pdf, src):
            return pdf
        _convert_pdf(src, pdf)
        _write_meta(pdf, rel, fingerprint)
    return pdf


def _write_meta(pdf: str, rel: str, fingerprint: dict) -> None:
    """写 sidecar（JSON）。同样不能用 rename：先写 .part 再 copyfile 覆盖。"""
    meta = {"rel": rel, "src": fingerprint, "pdf_size": os.path.getsize(pdf),
            "ts": time.time()}
    data = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    tmp = _meta_path(pdf) + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    shutil.copyfile(tmp, _meta_path(pdf))
    try:
        os.unlink(tmp)
    except OSError:
        pass


def _convert_pdf(src: str, pdf: str) -> None:
    """跑一次 soffice 并把结果写到 pdf（不含缓存判定，调用方需持锁）。"""
    workdir = tempfile.mkdtemp(prefix="lo-")
    profile = tempfile.mkdtemp(prefix="loprof-")
    try:
        proc = subprocess.run(
            [settings.SOFFICE_PATH, "--headless", "--norestore",
             f"-env:UserInstallation=file://{profile}",
             "--convert-to", "pdf", "--outdir", workdir, src],
            capture_output=True, text=True, cwd=workdir,
            timeout=SOFFICE_TIMEOUT, start_new_session=True,
        )
        produced = None
        for fn in os.listdir(workdir):
            if fn.lower().endswith(".pdf"):
                produced = os.path.join(workdir, fn)
                break
        if not produced:
            raise RuntimeError(
                f"LibreOffice 未产出 PDF（exit={proc.returncode}）: "
                f"{(proc.stderr or proc.stdout or '')[-300:]}")
        # 注意：这里**不能**用 os.replace/os.rename —— OUTPUT_CACHE 在 sfs_turbo 上，
        # 是 NFSv3（无 rename 语义），实测 os.replace 直接 EPERM（Operation not permitted）。
        # 原地覆盖写：先写 .part，再 copyfile 到目标名（copyfile 是 open+write，不含 rename），
        # 最后删 .part。代价是目标文件在被覆盖的瞬间不是原子的，所以 _pdf_is_fresh
        # 还要校验大小，避免把半截文件当成有效缓存返回。
        tmp = pdf + ".part"
        shutil.copyfile(produced, tmp)
        shutil.copyfile(tmp, pdf)
        try:
            os.unlink(tmp)
        except OSError:
            pass
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
        shutil.rmtree(profile, ignore_errors=True)


# ── 下载状态查询（读 task_traj_records 的产物列） ───────────────────────────

def artifact_rows(instance_id: str) -> dict[str, dict]:
    """该实例的产物下载状态，key = traj_name。"""
    from ..core.database import get_connection
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT traj_name, artifacts_status, error, artifact_files, "
            "artifact_bytes, artifact_downloaded_at, artifact_complete, updated_at "
            "FROM task_traj_records WHERE instance_id=?",
            (instance_id,),
        ).fetchall()
    return {r["traj_name"]: dict(r) for r in rows}
