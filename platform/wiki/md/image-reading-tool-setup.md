---
title: 非原生多模态：image-reading 工具配置指南
category: 平台使用
tags:
- image-reading
- 多模态
- 沙箱配置
- harness
summary: 如何用 linux-image-reading-tool 沙箱配置配合文本模型 + image-reading 工具，实现非原生多模态读图。
is_pinned: false
sort_order: 120
author: admin
updated_by: admin
created_at: '2026-12-28T00:00:00'
updated_at: '2026-12-28T00:00:00'
---

# 非原生多模态：image-reading 工具配置指南

> 适用：主模型只接收文本，需要读图时通过 image-reading / vision MCP 调用独立 VL 模型。
> 检查时间：2026-12-28，基于 `settings/harness` 与 `settings/sandbox` 当前配置。

## 1. 两种多模态方式的区别

| 方式 | 模型输入 | 读图链路 | 配置重点 |
|---|---|---|---|
| 原生多模态 | 模型直接接收 `image` | 图片随请求发给主模型 | 模型 `input` / `modalities` 包含 `image` |
| 非原生多模态（推荐配 image-reading） | 主模型只接收 `text` | 模型调用 image-reading MCP → VL 模型读图 → 返回文字 | 模型只声明 `text`，并启用 image-reading 工具 |

如果模型已经声明支持图片，模型会优先原生读图，image-reading 工具和 `VL_*` 配置基本不会生效。所以**非原生方案的关键是先把主模型限制为纯文本**。

## 2. 沙箱配置：linux-image-reading-tool

平台已有一条可直接使用的沙箱配置：

```text
名称：linux-image-reading-tool
文件：platform/settings/sandbox/linux_19.yaml
沙箱 key：x86_cpu
镜像：swr.cn-east-4.myhuaweicloud.com/rl_team/multiharness:26.12.23
```

已确认它正确启用了 image-reading 工具，关键 env：

```yaml
- name: IMAGE_READING
  value: 'on'
- name: IMAGE_READING_PATH
  value: /home/ma-user/claude_code_image_reading_tool/mcp-image-reading/server.js
- name: VL_API_URL
  value: http://115.120.62.121:8082/v1
- name: VL_API_KEY
  value: sk-...
- name: VL_MODEL_ID
  value: gemini-3.8-flash
```

说明：

- `IMAGE_READING=on`：告诉 harness 启用 image-reading 工具；
- `IMAGE_READING_PATH`：Linux 沙箱内 MCP server 路径；
- `VL_API_URL` / `VL_API_KEY` / `VL_MODEL_ID`：image-reading 工具实际调用的视觉模型，和主模型无关，可以使用不同网关/Key。

新建任务时在「沙箱配置」下拉里选择 `linux-image-reading-tool` 即可。

## 3. Harness 配置要点

不同 harness 的开关位置不同：

### 3.1 OpenClaw / OpenClaw TUI

- 模型只声明文本输入：

```json
"input": ["text"]
```

- 工具白名单加 `image_reading`：

```json
"tools": {
  "allow": ["image_reading", "..."]
}
```

- 示例：`harness/openclaw-tui/harness-153/1.0`
  - 模型 `glm-5.3` 的 `input` 只有 `["text"]`；
  - `tools.allow` 包含 `image_reading`；
  - 沙箱 env 来自 `linux-image-reading-tool`。
  - 结论：原生多模已关闭，工具已启用，配置正确。

### 3.2 Claude Code

- 只需要沙箱 env：`IMAGE_READING=on` + `IMAGE_READING_PATH`；
- `claudecode_client.py` 会自动把 image-reading MCP 注入 Claude Code SDK；
- CC 的 `cc_settings.json` 没有“模型 input/modalities”字段，因此没有显式的原生多模开关；
- 如果必须严格禁止主模型直接吃图，需要使用纯文本模型/网关，或者只通过工具传本地图片路径；
- 示例：`harness/claude-code/harness-124/3.1_max`、`3.1_xhigh`、`draft`，均已设置 `IMAGE_READING=on`。

### 3.3 OpenCode

- 模型声明为纯文本：

```json
"modalities": { "input": ["text"], "output": ["text"] }
```

- 启用 vision MCP，并允许工具：

```json
"mcp": {
  "vision": {
    "type": "local",
    "command": ["node", "/home/ma-user/claude_code_image_reading_tool/mcp-image-reading/server.js"],
    "enabled": true
  }
},
"permission": { "vision_image_reading": "allow" },
"agent": { "main": { "tools": { "vision_image_reading": true } } }
```

- 建议在 agent prompt 里明确：主模型只能收文本，读图必须调用 `vision_image_reading`，禁止用 read 打开图片或输出 Base64。
- 示例：`harness/opencode/harness-158/draft`，原生多模已关闭，vision 工具已启用，配置正确。

### 3.4 JiuwenSwarm（jiuwenswarm-dev / jiuwenswarm-xiaoyi）

- 启用 MCP：

```yaml
mcp:
  servers:
    - name: image-reading
      enabled: true
      transport: stdio
      command: node
      args:
        - /home/ma-user/claude_code_image_reading_tool/mcp-image-reading/server.js
      env:
        VL_API_URL: http://115.120.62.121:8082/v1
        VL_API_KEY: sk-...
        VL_MODEL_ID: gemini-3.8-flash
```

- 关闭原生读图：
  - `react.enable_read_image_multimodal` 不配置或显式 `false`；
  - 模型 `modalities` 不要写 `[text, image]`，纯文本用 `[text]` 或不声明。
- 已检查的启用 image-reading 的配置（harness-94 的 4.0~14.0 / agent_mode、harness-100/108/134/157、xiaoyi 95/99/106）都没有打开 `enable_read_image_multimodal`，也没有声明 image modality，属于正确的非原生方案。

### 3.5 OpenJiuwen / TaiChu

- 都通过沙箱 env 控制：
  - `IMAGE_READING=on`
  - `IMAGE_READING_PATH=/home/ma-user/claude_code_image_reading_tool/mcp-image-reading/server.js`
  - `VL_API_URL` / `VL_API_KEY` / `VL_MODEL_ID`
- 客户端会在启动时注入 `mcp:image-reading`（OpenJiuwen）或从工具清单加载（TaiChu）。
- 模型保持纯文本即可，不需要额外的 modality 声明。

## 4. 当前配置检查结论

| Harness 配置 | image-reading 工具 | 原生多模 | 结论 |
|---|---|---|---|
| openclaw-tui / harness-153 / 1.0、draft | `tools.allow` 含 `image_reading`，env `IMAGE_READING=on` | 模型 `input=["text"]`，已关闭 | 正确 |
| claude-code / harness-124 / 3.1_max、3.1_xhigh、draft | env `IMAGE_READING=on`，客户端自动注入 MCP | CC 无 modality 字段，无显式原生开关 | 正确（无原生配置） |
| opencode / harness-158 / draft | `vision_image_reading` + vision MCP | `modalities.input=["text"]`，已关闭 | 正确 |
| jiuwenswarm-dev / harness-94 4.0~14.0、agent_mode | `mcp.servers[image-reading].enabled=true` | 未开 `enable_read_image_multimodal`，无 image modality | 正确 |
| jiuwenswarm-dev / harness-100、108、134、157 | 同上 | 同上 | 正确 |
| jiuwenswarm-xiaoyi / harness-95、99、106 | 同上 | 同上 | 正确 |

沙箱配置 `linux-image-reading-tool`（`linux_19.yaml`）的 `IMAGE_READING=on`、路径和 VL 三件套均完整，可直接使用。

平铺兜底 / 历史配置：

- `settings/openclaw/image_reading*`：模型 `input` 只含 `text`，`tools.allow` 含 `image_reading`，属于正确的工具方案；其中 `image_reading_ppt_20261014` 没有配置 `image_reading` 工具，只是纯文本模型；
- `settings/jw_xiaoyi_config.yaml`：`image-reading` MCP 已启用，未声明 image modality，正确；
- `settings/jw_dev_config.yaml`：`modalities: [text, image]` 且 `image-reading` 为 `enabled: false`，属于原生多模配置，不是工具方案。

反向例子（不要混用）：

- `jiuwenswarm-dev` 的 15.0 / 16.0：模型声明了 `[text, image]`，同时 image-reading MCP 为 `enabled: false` —— 这是原生多模配置，不走工具；
- 如果希望走 image-reading，请把 `modalities` 改为纯文本并启用 MCP，不要同时保留 image modality。

## 5. 新任务配置步骤

1. 选一个已启用 image-reading 工具的 harness 配置版本（参考上表）；
2. 确认该版本的模型只声明文本：
   - OpenClaw：`input` 只含 `text`；
   - OpenCode：`modalities.input` 只含 `text`；
   - JiuwenSwarm：不要写 `[text, image]`，且 `enable_read_image_multimodal` 不为 `true`；
3. 确认工具已启用：
   - OpenClaw：`tools.allow` 有 `image_reading`；
   - OpenCode：vision MCP + `vision_image_reading`；
   - JiuwenSwarm：MCP `image-reading.enabled: true`；
4. 沙箱配置选择 `linux-image-reading-tool`；
5. 填好 `VL_API_URL` / `VL_API_KEY` / `VL_MODEL_ID`（如果使用自己的 VL 网关，修改沙箱配置里的这三个值或任务级环境变量覆盖）；
6. 新建任务并上传一张图片做冒烟验证。

## 6. 验证方法

- 查看任务 `run.log`，应能看到 `image_reading` / `vision_image_reading` 工具调用，而不是图片直接进入主模型请求；
- 检查 VL 网关日志，应有 `VL_MODEL_ID` 对应的视觉模型请求；
- 如果主模型请求里出现 `image` 类型内容，说明原生多模没有关闭，需要检查模型的 `input` / `modalities` / `enable_read_image_multimodal`。
