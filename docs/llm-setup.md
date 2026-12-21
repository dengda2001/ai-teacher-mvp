# LLM 接入（OpenAI 兼容）

`llm/` 只依赖 OpenAI 兼容的 `chat/completions` 协议，不绑定厂家。DeepSeek 是当前先接入的配置示例。

## 环境变量

按优先级读取（**base URL 和 model 必填，不默认绑定厂家**）：

```text
LLM_API_KEY     → OPENAI_API_KEY
LLM_BASE_URL    → OPENAI_BASE_URL
LLM_MODEL       → OPENAI_MODEL
LLM_EXPLAIN_MAX_TOKENS   # 可选，explain 默认 4096；推理型模型需要更大预算
LLM_PLAN_MAX_TOKENS      # 可选，planner 默认 4096，最小 512
LLM_FEEDBACK_MAX_TOKENS  # 可选，feedback 默认 1024；避免 reasoning 占满正文预算
LLM_HINT_MAX_TOKENS      # 可选，hint 默认 256
LLM_PRICE_PERIOD         # 可选，auto | peak | off_peak，默认 auto（按 UTC 时间判断峰谷）
LLM_MAX_COST_RMB         # 可选，Gateway 累计人民币成本上限；spent >= cap 时不再调用 provider
LLM_EXPLAIN_TOOLS        # 可选，explain 有界 tool 切片开关；默认开，0/false/no/off/disabled 关闭
LLM_TOOL_DB_PATH         # 可选，lookup_formula 只读 DB 路径（优先 AIT_DB_PATH，默认 data/ch23.sqlite）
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
export LLM_MODEL=deepseek-flash
```

### OpenAI

```bash
export LLM_API_KEY=sk-...
export LLM_BASE_URL=https://api.openai.com/v1
export LLM_MODEL=gpt-4o-mini
```

其他兼容 OpenAI `/chat/completions` 的服务同理：改 `LLM_BASE_URL` + `LLM_MODEL` 即可。

## DeepSeek V4.1 Flash 计费（人民币 RMB/CNY）

`llm/pricing.py` 内置 **人民币（RMB/CNY）** 价格表，当前覆盖 `deepseek-flash`
（DeepSeek-V4.1-Flash-1214），并接受别名：`deepseek-v4.1-flash`、`deepseek-v4-flash`、
`deepseek-v4.1-flash-1214` 以及 snapshot 风格名称（如 `deepseek-flash-1214`、
`deepseek-v4.1-flash-20261214`）。不在表内的模型 `cost_rmb` 为 `null`。

价格单位：**人民币（CNY/RMB）/ 1M tokens**。来源：
<https://api-docs.deepseek.com/quick_start/pricing/>（retrieved 2026-12-21）。

| 项目 | Off-peak（闲时） | Peak（峰时） |
|---|---:|---:|
| Input（cache hit，缓存命中） | ¥0.02 | ¥0.04 |
| Input（cache miss，缓存未命中） | ¥1.00 | ¥2.00 |
| Output（输出） | ¥4.00 | ¥8.00 |

- Peak 时段：**UTC 周一至周五 01:00–04:00 与 06:00–10:00**（北京时间周一至周五
  09:00–12:00 与 14:00–18:00）；其余时间（含周末）为 off-peak。
- 本实现只按 UTC 星期与时间窗判断峰谷，**不建模中国法定节假日**（官方页面注明节假日按
  off-peak 处理，如需精确可后续接入节假日日历）。
- `LLM_PRICE_PERIOD=auto`（默认）按当前 UTC 时间判断；`peak` / `off_peak` 可强制指定，
  用于测试或运维对账。
- 缓存 token 计费：
  - provider 返回 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` 时按实际值计费；
    OpenAI 风格 `prompt_tokens_details.cached_tokens` 作为 hit 回退。
  - 两者都缺省时，全部 `prompt_tokens` 按 cache miss 计费；只缺其一时用
    `prompt_tokens` 推导另一项。
  - 输出 token 按 output 单价计费；结果为 `round(..., 12)` 保留极小成本。
- 公开函数：`price_period(at_utc)`、`is_peak(at_utc)`、`canonical_model(model)`、
  `compute_cost_rmb(model, prompt_tokens, completion_tokens, cache_hit_tokens=None,
  cache_miss_tokens=None, at_utc=None)`。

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

## Trace / 成本（RMB）/ 延迟

- 路径：`create_app(trace_path=...)` > `AIT_TRACE_PATH` > 仓库根 `trace.jsonl`（`api.server --trace-path` 也可指定）。
- 写入：JSONL 追加，线程安全（进程内锁），每条事件加 `ts`（epoch 秒）；写入前会把 `LLM_API_KEY`/`OPENAI_API_KEY` 等敏感值替换成 `[redacted]`，不记录 prompt 原文或学生隐私（只保留 `prompt_hash`）。
- `GET /api/trace?n=50` 返回最后 `n` 条合法 JSON 事件（按文件顺序，鉴权同学生端 cookie）。
- 真实 LLM 装配成功时写一条 `type="components"` 事件（`selected="llm"`, `mode`, `provider`, `model`）；Dev 回退只写日志，不写 trace 文件。
- `LLMGateway` 的 `type="llm_call"` 事件字段（complete 与 stream 形状一致）：
  - 通用：`ts`, `mode`（`complete`/`stream`）, `provider`, `model`, `trace_id`, `purpose`（`explain_plan`/`explain`/`followup`/`hint`/`feedback`/`judge` 等）, `prompt_hash`, `latency_ms`, `fallback`
  - 成功：`prompt_tokens`, `completion_tokens`, `total_tokens`, `cache_hit_tokens`, `cache_miss_tokens`, `finish_reason`, `cost_rmb`（**人民币 RMB/CNY**；`deepseek-flash` 系列按价格表计算，未知模型为 `null`）
  - 失败：`error`, `retryable`, `status_code`（脱敏后的错误摘要；`cost_rmb` 为 `null`）
- `type="llm_parse_error"`：`complete_json` 解析失败（非 JSON 或非 object）时写入，字段
  `trace_id`, `purpose`, `model`, `provider`, `prompt_hash`, `error`（截断到 200 字符的响应
  摘要，不含 prompt 原文）, `retryable=false`。planner 因此在 `/api/trace` 中可见 fallback 原因。
- `type="cost_cap_exceeded"`：成本上限拦截时写入，字段 `spent_rmb`, `cap_rmb`, `trace_id`,
  `purpose`, `provider`, `model`, `mode`；此时不会调用 provider。
- M1a explain tool 切片事件（不含 prompt 原文/工具参数原文/答案/PII）：
  - `type="tool_call"`：`trace_id`, `tool`, `args_hash`（sha256 前 12 位）, `args_keys`, `kp_id`；
  - `type="tool_result"`：`trace_id`, `tool`, `ok=true`, `result_count`, `kp_ids`, `elapsed_ms`；
  - `type="tool_denied"`：未知/未授权工具（allowlist 拒绝），`tool`, `reason`, `error_code="tool_denied"`；
  - `type="tool_error"`：schema 错误（`stage="schema"`, `error_code="invalid_args"`）、超时（`stage="timeout"`, `error_code="timeout"`）或工具异常（`stage="tool"`, `error_code="tool_error"`）；
  - `type="explain_tool_summary"`：每次启用的 explain tool 调用结束写一条，字段
    `enabled`, `provider_supports_tools`, `max_steps`(2), `steps`, `tool_calls_requested`,
    `tool_names`, `tool_called`, `tool_ok`, `tool_result_count`, `denied`, `errors`,
    `error_codes`, `grounded`, `formula_used`, `ungrounded_detected`, `grounding_checked`,
    `fallback`, `fallback_used`, `trace_id`, `kp_id`, `segment_id`, `latency_ms`。
  - `llm_call`（`mode="complete"`）在响应含 `tool_calls` 时附加 `tool_calls: [name...]`；
    explain tool planning 调用的 `purpose="explain_tool_plan"`，最终流式讲解仍为 `purpose="explain"`。

### 成本上限（Cost Cap，人民币）

- 构造：`LLMGateway(..., max_cost_rmb=0.5)`；或 `build_llm_components(max_cost_rmb=...)`；
  未显式传入时读取 `LLM_MAX_COST_RMB`（非法/负数按未设置处理）。
- 累计口径：`complete` 与 `stream` 返回的成功响应 `usage.cost_rmb` 都会累加到
  `gateway.spent_cost_rmb`（重试/fallback 成功调用也计入）；`cost_rmb` 为 `null` 的调用不计入。
- 每次调用 provider 之前检查：若 `spent_cost_rmb >= max_cost_rmb`，抛出
  `LLMError("LLM cost cap exceeded", retryable=False)` 并写 `cost_cap_exceeded` trace，
  不发出请求。注意这是**调用前检查**：当 `spent < cap` 时当前这次调用仍会执行，其成本可能
  使累计值略超上限，下一次调用才会被拦截。
- 与 fallback 的配合：explain → 模板 fallback，planner → 确定性分组，
  grader → `needs_judge`；成本上限错误本身 `retryable=False`，不会在同一次调用内重试。
- 可读属性：`gateway.spent_cost_rmb`、`gateway.remaining_cost_rmb`（无上限时为 `None`）。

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

- `LLMTeacher`：explain / followup / feedback / hint，读取 `prompts/`；`explain_stream` 内置 M1a 有界 tool 切片（默认启用，见下）
- `LLMPlanner`：把 KP 拆成 1–4 段；`max_tokens` 默认 4096（`LLM_PLAN_MAX_TOKENS` 可覆盖，
  最小 512；构造参数 `plan_max_tokens` 优先），避免推理 token 占满旧 800 预算导致
  `finish_reason=length`
- `LLMGrader`：numeric 规则判分 + short_text LLM judge
- `LLMGateway`：Observe（trace/token/RMB 成本）→ Reliability（重试一次/fallback/cost cap）→ Provider；`emit_trace(event)` 供 Teacher 写工具事件
- 流式：`gateway.stream()` 逐段 yield；`explain_kp` / `followup_agent` 转 `explain_chunk` / `followup_chunk`

## explain 有界 tool 切片（M1a）

- **启用**：仅当 `LLM_EXPLAIN_TOOLS` 未关闭且 provider 声明 `supports_tools=True`
  （`OpenAICompatibleProvider` 支持 OpenAI `tools` / `tool_calls`）。未声明能力的
  fake/旧 provider 自动走原单次 `stream` 路径；也可用 `LLMTeacher(explain_tools=False)`
  或 `build_llm_components(explain_tools=False)` 关闭。`build_llm_components` 新增
  可选 `explain_tools`、`tool_context` 参数（与 `trace_sink` 一样传入即可）。
- **流程（max_steps=2 / 最多 1 次工具调用）**：
  1. **真流式（OpenAI 兼容 provider，`supports_stream_tools=True`）**：messages 加
     `prompts/explain/tools.md` 策略，第 1 步直接带
     `tools=[lookup_formula]` 与 `tool_choice="auto"` 发起 `stream`（purpose=`explain_tool_plan`）；
     provider 在流中边产出 `content` chunk 边累积 `delta.tool_calls`。
     - 无 `tool_calls`：chunk 已实时通过 `on_chunk` 转发给前端（模型步数 1，不额外等待）；
     - 有 `tool_calls`（正文通常为空）：只取第一个经
       `tools.execute_tool`（Trace → Allowlist → Schema → Timeout → Tool）执行，把
       assistant `tool_calls` + `role:"tool"` 追加为消息，不带 `tools` 发起第 2 步
       `stream`（purpose=`explain`），chunk 实时转发；模型步数 2。
  2. **兼容路径**：provider 未声明 `supports_stream_tools`（测试/旧 fake）时退回
     「非流式 planning + 流式 final」；planning 失败降级为无工具流式讲解。
- **工具**：`lookup_formula(topic)` 只读 SQLite `equation` + `knowledge_point`
  （formula-sheet KP 优先），不读题库答案/学生数据；DB 来源按
  `tool_context`/`state.db_path`/`LLM_TOOL_DB_PATH`/`AIT_DB_PATH`/`data/ch23.sqlite`
  解析，可用 `state.tool_repos` 注入 repos。
- **Fallback**：工具被拒绝（`tool_denied`）、参数/hash schema 错误（`invalid_args`）、
  超时（`timeout`，默认 1.0s，可用 `tool_timeout_s` 配置）或 tool 异常时写 trace，
  错误作为 tool 结果交回模型继续（`fallback` 记录错误码）；planning 调用失败时降级
  为无工具流式讲解；最终 LLM 失败仍由 `explain_kp` 的确定性模板兜底。
- **Grounding**：允许公式来自材料 `equations`/公式 blocks + 工具成功结果；
  `llm/explain_agent.py` 做归一化匹配（空白/×/上下标/下标）。
  - 流式路径：token 已实时发给前端，无法撤回；若完整文本含允许集之外的 `=` 公式，
    保留已流出的原文，在 summary/trace 记 `grounded=false`、`ungrounded_detected=true`
    （空输出才替换为确定性 fallback）；非流式/缓冲兼容路径仍在发送前替换为
    确定性 fallback（`fallback="ungrounded"`，`ungrounded_detected=true`，最终 `grounded=true`）。
- **测试**：`tests/test_tool_slice.py`；eval 见 `evals/cases/tool_slice.yaml` 与
  `docs/eval.md`。

## 注意

- 客户端/日志不要打印 `LLM_API_KEY`；仓库代码不会把 key 写进日志或 trace。
- 真实学生数据前需要脱敏/DPIA；trace 不要存原始学生隐私。
- 所有成本字段统一为 **人民币**：`LLMUsage.cost_rmb`、trace `cost_rmb`、上限
  `LLM_MAX_COST_RMB` / `max_cost_rmb`；不使用其他币种字段。
- 模型不可用/超时/超出 cost cap 时：explain 走模板 fallback（若 tool planning 失败
  先尝试一次无工具流式讲解），planner 走确定性分组，grader 返回 `needs_judge`。
- 真实 provider 若使用推理型模型，planning 调用（`complete`）也会消耗 reasoning
  token；`LLM_EXPLAIN_MAX_TOKENS` 需留足预算。若模型/网关不支持 OpenAI `tools`，
  切片自动退回普通流式讲解，不报错。
- 推理型模型（如返回 `reasoning_content` 的模型）会先消耗 token 做推理；若
  `finish_reason=length` 且正文为空，provider 会显式报错而不是静默返回空串。可提高
  `LLM_EXPLAIN_MAX_TOKENS` / `LLM_PLAN_MAX_TOKENS`（如 4096/8192），或改用非推理模型
  （如 `deepseek-chat`；注意 `deepseek-chat` 当前不在人民币价格表中，`cost_rmb` 为 `null`）。
