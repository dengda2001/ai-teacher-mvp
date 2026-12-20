# LLM 接入（OpenAI 兼容）

`llm/` 只依赖 OpenAI 兼容的 `chat/completions` 协议，不绑定厂家。DeepSeek 是当前先接入的配置示例。

## 环境变量

按优先级读取（**base URL 和 model 必填，不默认绑定厂家**）：

```text
LLM_API_KEY     → OPENAI_API_KEY
LLM_BASE_URL    → OPENAI_BASE_URL
LLM_MODEL       → OPENAI_MODEL
LLM_EXPLAIN_MAX_TOKENS   # 可选，explain 默认 4096；推理型模型需要更大预算
LLM_FEEDBACK_MAX_TOKENS  # 可选，feedback 默认 1024；避免 reasoning 占满正文预算
LLM_HINT_MAX_TOKENS      # 可选，hint 默认 256
```

### `.env` 自动加载

`api.server` 启动和 `create_app()`（包括 `uvicorn api.app:create_app --factory`）都会读取仓库根 `.env`（如果存在）：

- 优先级：**已存在的 shell 环境变量 > `.env`**；`.env` 不会覆盖已设置的变量。
- 忽略空行和 `#` 注释；支持可选的 `export ` 前缀；会去掉值两侧成对的单/双引号。
- 只加载配置，不打印任何值；`LLM_API_KEY` 不会出现在日志或 trace 中。
- `.env` 已被 `.gitignore` 忽略，不要提交。

### DeepSeek

```bash
export LLM_API_KEY=sk-...
export LLM_BASE_URL=https://api.deepseek.com
export LLM_MODEL=deepseek-chat
```

### OpenAI

```bash
export LLM_API_KEY=sk-...
export LLM_BASE_URL=https://api.openai.com/v1
export LLM_MODEL=gpt-4o-mini
```

其他兼容 OpenAI `/chat/completions` 的服务同理：改 `LLM_BASE_URL` + `LLM_MODEL` 即可。

## BFF / API 组件选择

`api.app.create_app()` 默认按环境变量装配组件（也可以直接传入 `teacher`/`grader`/`planner` 注入，测试仍兼容）。组件模式：

| 配置 | 行为 |
|---|---|
| `AIT_COMPONENTS=auto`（默认） | LLM 配置完整（`LLM_*` 或 `OPENAI_*` 三件套齐全）时装配真实 `LLMTeacher`/`LLMGrader`/`LLMPlanner`；配置不完整或装配失败时回退到 `api/dev_components.py` 并打印一行 warning。 |
| `AIT_COMPONENTS=llm` | 必须使用真实 LLM 组件；配置缺失或 `build_llm_components()` 失败会立即报错（`python -m api.server` 退出码 2），**不会静默回退 Dev**。 |
| `AIT_COMPONENTS=dev` | 强制使用确定性 Dev 组件（不调用 LLM）。 |
| `AIT_DEV_COMPONENTS=1` | 等价于 `dev`（`AIT_COMPONENTS` 显式设置时优先）。 |

CLI（`python -m api.server --help`）也支持：

```bash
python -m api.server --port 8100 --components auto   # auto | llm | dev
python -m api.server --port 8100 --trace-path /tmp/ait_trace.jsonl
```

真实组件通过 `llm.build_llm_components(trace_sink=<jsonl sink>)` 装配，trace sink 与 `/api/trace` 读取同一个文件。

## Trace / 成本 / 延迟

- 路径：`create_app(trace_path=...)` > `AIT_TRACE_PATH` > 仓库根 `trace.jsonl`（`api.server --trace-path` 也可指定）。
- 写入：JSONL 追加，线程安全（进程内锁），每条事件加 `ts`（epoch 秒）；写入前会把 `LLM_API_KEY`/`OPENAI_API_KEY` 等敏感值替换成 `[redacted]`，不记录 prompt 原文或学生隐私（只保留 `prompt_hash`）。
- `GET /api/trace?n=50` 返回最后 `n` 条合法 JSON 事件（按文件顺序，鉴权同学生端 cookie）。
- 真实 LLM 装配成功时写一条 `type="components"` 事件（`selected="llm"`, `mode`, `provider`, `model`）；Dev 回退只写日志，不写 trace 文件。
- `LLMGateway` 的 `type="llm_call"` 事件字段：
  - 通用：`ts`, `mode`（`complete`/`stream`）, `provider`, `model`, `trace_id`, `purpose`（`explain_plan`/`explain`/`followup`/`hint`/`feedback`/`judge` 等）, `prompt_hash`, `latency_ms`, `fallback`
  - 成功：`prompt_tokens`, `completion_tokens`, `total_tokens`, `finish_reason`, `cost_usd`（当前 OpenAI 兼容 provider 不计算价格，未知时为 `null`）
  - 失败：`error`, `retryable`, `status_code`（脱敏后的错误摘要；`cost_usd` 为 `null`）

## 代码装配

```python
from llm import build_llm_components
from runtime.teaching.graph import GraphDeps, build_graph

components = build_llm_components(trace_sink=my_jsonl_sink)
graph = build_graph(
    GraphDeps(
        repos=repos,
        ctx=ctx,
        teacher=components.teacher,
        grader=components.grader,
        planner=components.planner,
    )
)
```

- `LLMTeacher`：explain / followup / feedback / hint，读取 `prompts/`
- `LLMPlanner`：把 KP 拆成 1–4 段
- `LLMGrader`：numeric 规则判分 + short_text LLM judge
- `LLMGateway`：Observe（trace/token）→ Reliability（重试一次/fallback）→ Provider
- 流式：`gateway.stream()` 逐段 yield；`explain_kp` / `followup_agent` 转 `explain_chunk` / `followup_chunk`

## 注意

- 客户端/日志不要打印 `LLM_API_KEY`；仓库代码不会把 key 写进日志或 trace。
- 真实学生数据前需要脱敏/DPIA；trace 不要存原始学生隐私。
- 模型不可用/超时时：explain 走模板 fallback，planner 走确定性分组，grader 返回 `needs_judge`。
- 推理型模型（如返回 `reasoning_content` 的模型）会先消耗 token 做推理；若 `finish_reason=length` 且正文为空，provider 会显式报错而不是静默返回空串。可提高 `LLM_EXPLAIN_MAX_TOKENS`（如 4096/8192），或改用非推理模型（如 `deepseek-chat`）。
