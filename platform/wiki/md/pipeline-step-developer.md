---
title: 流水线模块开发指南
category: 平台使用
tags:
- 流水线
- 步骤
- 二次开发
- 接入
summary: 给写步骤脚本 / 接入新模块的开发者：沙箱交付物怎么在步骤间流转、目录和路径在哪、input.json/result.json 接口、登记步骤类型的步骤、上传与增量。
is_pinned: false
sort_order: 131
author: admin
updated_by: admin
created_at: '2026-12-28T10:00:00'
updated_at: '2026-12-28T10:00:00'
---

# 流水线模块开发指南（写步骤脚本 / 接入新模块）

> 面向要在流水线里加一个步骤的人（包括 agent 开发者）。只讲一件事：一个模块怎么接进「沙箱交付物 → 下一个模块 → 上传」这条链。
> 参数分层、结论判定、错误码等细节见 [多步骤流水线设计与实现](#/wiki/pipeline_steps) 和文档中心「流水线步骤接口说明」。

## 一、整体逻辑

一个样本从 config 开始，在一个沙箱里把流水线的步骤**按顺序跑完**，最后整包上传到 OBS：

```
config.yaml + 样本 config（configs）
        │
        ▼
┌─ 沙箱：一个样本一个工作目录，整条流水线的所有步骤共用 ─────────────┐
│                                                                    │
│  第一步 rollout（跑 harness）                                       │
│    产出：沙箱交付物 —— 任务根目录下的 logs/、logs_proxy/、          │
│          harness 自己的会话文件……                                   │
│                       │                                            │
│  后续步骤 reuse（例如 reformat、你新加的模块）                      │
│    在同一个目录里接着跑，只关心目录，不关心里面具体有哪些文件       │
│    结果写回同一个目录（例如 logs/roller、logs/panguml）             │
│                       │                                            │
└───────────────────────┼────────────────────────────────────────────┘
                        ▼
           本样本所有步骤结束后：沙箱交付物整包增量上传到 OBS
           {traj_save_path}/{config_stem}/
                        │
                        ▼（多阶段流水线）
           下一阶段只跑本阶段通过的样本（include.jsonl），
           并按需把本阶段该样本的 OBS 目录导入新沙箱的 _upstream/<节点ID>/
```

三句话概括：

1. **步骤之间靠「同一个沙箱 + 同一个目录」衔接，不靠文件清单。** 前一步留下的目录就是后一步的输入；后一步只要声明读哪些目录、写哪些目录（相对任务根），目录里有什么文件由脚本自己决定。
2. **额外参数走 input.yaml。** 在「代码管理」给代码仓配一份 input.yaml（键用 JSON Schema 校验），模板 / 算子模板 / 页面上的「规则」勾选项覆盖同名值，最终解析好交给脚本。
3. **上传不是每步各传一次，而是样本跑完后整包上传一次**，用 `obsutil cp -r -f -u`（`-u` 增量，只传新增和变化的文件）。所以新模块的输出只要写进任务根下约定的目录，就会和 rollout 的产物一起上传，不需要单独申报上传。

## 二、沙箱里的路径

以 Linux 沙箱为例（`workspace` 是沙箱配置里的 `sandbox_config.workspace`，例如 `/home/ma-user/workspace`）。

| 位置 | 是什么 |
|---|---|
| `{workspace}/{代码包顶层目录}/`（如 `{workspace}/openclaw-task/`） | **任务根目录**。所有步骤的相对路径都以它为基准；第一步（rollout）的代码解压在这里，脚本的 cwd 也在这里 |
| `{任务根}/logs/` | rollout 和 reformat 等的产物；**会被上传**（含 `logs/roller/`、`logs/panguml/`） |
| `{任务根}/logs_proxy/` | 本地网关的请求记录；**会被上传** |
| `{任务根}/` 下 harness 自己的目录（会话文件等） | 按 harness 类型各有不同，由平台按 harness 声明的上传路径整体上传 |
| `{workspace}/workdir/` | 运行过程文件；**会被上传**到 `{traj_save_path}/{config_stem}/` 下 |
| `{workspace}/_steps/{step_id}/attempt-001/` | 平台和步骤脚本的交接目录：`input.json`（平台写）、`result.json`（脚本写）、`step.log`（后续步骤的脚本输出）、`extra_config.yaml`（有 input 版本时写）；**会被上传**到 `{config_stem}/_steps/` 下 |
| `{workspace}/_code/{step_id}/` | 后续步骤用**自己的代码仓**时，代码解压在这里（不覆盖第一步的代码）；不指定代码仓则和第一步共用代码 |
| `{workspace}/_upstream/{节点ID}/` | 仅新阶段第一步：从上游阶段该样本的 OBS 目录下载来的结果（跨阶段导入） |

**能上传的只有**：任务根下的 `logs/`、`logs_proxy/`、根目录下 harness 声明的上传路径、`workdir/`、`_steps/`、各 agent workspace、`_upstream/`（如果写在里面的话）。写到别的地方只在本沙箱内可见，下游拿不到。所以新模块的输出请放在 `{任务根}/logs/<模块名>/` 这类目录下。

### 脚本拿到的环境变量

| 变量 | 内容 |
|---|---|
| `HIVE_STEP_INPUT` | 本步 `input.json` 的路径 |
| `HIVE_STEP_OUTPUT` | 本步 `result.json` 要写的路径 |
| `HIVE_STEP_ID` | 本步的步骤 id |
| `HIVE_EXTRA_CONFIG` | 本步 input.yaml 原文的路径（这一步选了 input 版本才有），脚本自行解析 |
| `HIVE_UPSTREAM_DIR` | 第一个导入的上游阶段结果目录（仅新阶段第一步） |
| 模板 / 配置模板里的 `step_env` | 本步自定义的环境变量 |
| `HIVE_SKIP_INLINE_EXPORT=1` | 模板里有接管内嵌导出的步骤（如 reformat）时，平台自动给第一步 rollout 加上的 |

## 三、脚本接口（两个文件）

目录：`{workspace}/_steps/{step_id}/attempt-001/`

**输入 `input.json`**（平台写，`hive.step-input/v1`）：

```json
{
  "schema": "hive.step-input/v1",
  "task": {"config_name": "config_001.json", "task_idx": 0, "harness": "claude-code",
           "data_config": ".../config_001.json", "traj_obs_root": "obs://bucket/{traj_save_path}/{config_stem}/"},
  "step": {"id": "mycheck", "type": "mycheck", "attempt": 1,
           "params": {"max_items": 100, "skip_empty": true}},
  "inputs": {
    "task_root": {"kind": "dir", "path": ".", "local_path": "/home/ma-user/workspace/openclaw-task",
                  "obs_uri": "obs://.../", "available_locally": true, "from": "rollout.task_root"}
  },
  "path_map": {},
  "upstream": {"node1": {"decision": "pass", "params": {}}, "reformat": {"decision": "pass", "params": {"sft_count": 0}}}
}
```

- `step.params` = input.yaml 解析结果 ∪ 规则勾选（规则优先）。
- `inputs.*.local_path` 就是目录（或文件）在沙箱里的绝对路径，直接读。
- `upstream.<步骤id>.params` 是前面每个步骤 `result.json` 里写的 `params`，用于给下游传业务结果（如数量、路径）。

**输出 `result.json`**（脚本写，`hive.step-result/v1`）：

```json
{
  "decision": "pass",
  "outputs": {"report": {"path": "logs/mycheck/report.json", "kind": "file"}},
  "params": {"checked": 12},
  "metrics": {"items": 12},
  "error": ""
}
```

- `decision`：`pass` / `reject` / `error`。不写 result.json 时按退出码判断（0 = pass，非 0 = error S008）。
- `outputs` 的 `path` 相对任务根目录；声明过的输出才有 OBS 地址，下游可以连线引用。
- `reject` 默认让样本失败（P003）；模板步骤上或算子模板里设了 `on_reject: continue` 才会继续跑下一步。
- 必需输入缺失平台在跑脚本前就拦住（P002），不用自己检查。

## 四、接入一个新模块

只需要三样东西，平台其余部分（校验、前端表单、模板、启动页、hive 执行）都自动跟上：

### 1. 写脚本（放代码仓，例如 `scripts/step_mycheck.py`）

```python
import json, os, sys

def main():
    step_input = json.load(open(os.environ["HIVE_STEP_INPUT"], encoding="utf-8"))
    params = step_input["step"].get("params") or {}
    task_root = step_input["inputs"]["task_root"]["local_path"]
    out_dir = os.path.join(task_root, "logs", "mycheck")
    os.makedirs(out_dir, exist_ok=True)
    # ... 读 task_root 下的交付物，写结果到 out_dir ...
    write(os.environ["HIVE_STEP_OUTPUT"], {
        "decision": "pass",
        "outputs": {"report": {"path": "logs/mycheck/report.json", "kind": "file"}},
        "params": {"checked": 1},
    })

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        json.dump({"decision": "error", "error": f"{type(e).__name__}: {e}"},
                  open(os.environ["HIVE_STEP_OUTPUT"], "w", encoding="utf-8"))
        sys.exit(1)
```

脚本在已有交付物上跑，不要假设是干净环境；产物写进任务根下的 `logs/` 或 `logs_proxy/` 才会被上传。

### 2. 登记步骤类型

文件：[`platform/api/services/pipeline_templates.py`] 的 `STEP_TYPES`，照 `reformat` 复制一份改：

```python
"mycheck": {
    "type": "mycheck", "version": "1", "label": "MyCheck（说明）",
    "consumes": [GROUP_C],                              # reuse 步骤一般只吃 C 组
    "sandbox": {"allowed": ["reuse"], "default": "reuse"},
    "harness_start": False, "first_only": False,
    "inputs": {"task_root": {"kind": "dir", "required": True},
               "stats": {"kind": "file", "required": True, "format": "traj_stats/v1"}},
    "default_inputs": {"task_root": "rollout.task_root", "stats": "rollout.stats"},
    "outputs": {"report": {"kind": "file", "path": "logs/mycheck/report.json", "format": "mycheck/v1"}},
    "params_schema": {"type": "object", "properties": {
        "max_items": {"type": "integer", "minimum": 1},          # 普通参数，在 input.yaml 里填
        "skip_empty": {"type": "boolean"},                       # boolean / enum 数组自动变成「规则」勾选框
    }},
    "default_code": {"same_as": "rollout", "main_python_file": "scripts/step_mycheck.py"},
},
```

登记后自动获得：
- 流水线编辑页「添加模块」出现该类型，节点自动显示输入 / 输出连线和参数校验；
- 算子模板的「步骤类型」下拉出现该类型，`params_schema` 里 boolean / enum 数组生成「规则」勾选项（覆盖 input.yaml 同名值）；
- 配置模板、启动页节点弹窗自动可用（启动时按节点修改校验也走同一套 `_check_overrides`）。

需要额外改前端的地方：只想换节点图标 / 中文短名时改 `platform/frontend/src/views/PipelineEditor.vue` 的 `typeIcon` / `typeShort`；想给启动页节点弹窗加专属字段，在 `platform/api/services/config_template_params.py` 的 `OPERATOR_FIELDS` 加字段，并在 `platform/frontend/src/components/ParamTabs.vue` 的 operator 模式加表单项。想让它开新阶段（`sandbox: new`）目前不支持，属于第二期。

### 3. 在代码管理里配 input.yaml

在「代码管理」给代码仓新建 / 修改 input.yaml 版本并设为默认，键与 `params_schema` 对应：

```yaml
max_items: 100
skip_empty: true
```

## 五、平台各部分在哪里（查代码用）

| 内容 | 位置 |
|---|---|
| 步骤类型定义、模板校验、展开成实例的 `pipeline.steps` | ``platform/api/services/pipeline_templates.py``：`STEP_TYPES`、`validate_steps`、`_check_overrides`、`expand_pipeline` |
| 配置模板（智能体 / 算子）字段与校验 | `platform/api/services/config_template_params.py` |
| 流水线任务编排（每阶段建实例、include.jsonl、导入上游、续跑） | `platform/api/services/pipeline_runs.py`、`platform/api/routers/pipeline_runs.py` |
| hive 读取 `config.yaml` 的 pipeline 配置 | `hive/utils/pipeline.py`：`StepConfig`、`parse_pipeline`、`build_step_input`、`normalize_result`、`restore_plan` |
| hive 按步骤执行、写 input.json / result.json、解析输出 | `hive/hive.py`：`_execute_pipeline`、`_execute_restore`、`_import_upstream`、`_upload_traj_to_obs`、`_upload_one` |
| 上传范围与增量上传 | `hive/hive.py` `_upload_traj_to_obs`（`-u` 增量，失败用 `-recover=<TaskId>` 只重传失败对象） |
| 前端：配置模板页、流水线编辑页、启动页 | `platform/frontend/src/views/ConfigTemplates.vue`、`PipelineEditor.vue`、`CreateInstance.vue`，`components/ParamTabs.vue`、`CreatePipelineRun.vue` |

## 六、OBS 上的样子

```
{traj_save_path}/{config_stem}/
├── logs/                 rollout 与各步骤的产物（roller/、panguml/、模块自己的 logs/<模块>/）
├── logs_proxy/
├── workdir/
├── _steps/{step_id}/attempt-001/{input.json, result.json, step.log, extra_config.yaml?}
├── ...                   harness 会话等原有内容
└── _upstream/...         （写在里面的导入内容，按模块需要）
```

失败或 reject 时也会上传已产生的部分交付物（只要沙箱起来了）。阶段实例重启、步骤级续跑时只开新沙箱从本实例自己的轨迹目录还原，不需要模块自己处理续跑。
