# Implement — BFF real LLM components, env selection, trace/cost

## 实现摘要

### 新增/修改文件
- `api/config.py`（新）：`.env` 解析/加载（shell 环境优先，忽略空行/注释，支持 `export ` 与成对引号，不打印值）、组件模式解析、LLM 配置就绪检查（`LLM_*` → `OPENAI_*`）、`ComponentConfigError`、secret 脱敏。
- `api/trace.py`（新）：`JsonlTraceSink`（JSONL 追加、进程内锁、自动 `ts`、`llm_call` 默认 `cost_usd: null`、脱敏）、`resolve_trace_path`、`read_trace_events`。
- `api/llm_setup.py`（新）：`auto|llm|dev` 组件解析；真实组件经 `llm.build_llm_components(trace_sink=...)` 装配；成功后写 `type="components"` trace 事件；auto 失败告警回退 Dev；llm 模式缺配置/构建失败抛 `ComponentConfigError`。
- `api/app.py`：`create_app` 调用 `load_env_file()`；解析统一 trace 路径并传给 service 与 LLM sink；新增 `components` 参数；`app.state.component_selection`；保留 `teacher/grader/planner` 注入兼容与 `_default_components()` 包装。
- `api/server.py`：启动先加载 `.env`；新增 `--components`、`--trace-path`；`--help` 说明环境变量；`ComponentConfigError` 退出码 2；日志配置在解析参数后（避免 `--help` 副作用）。
- `api/service.py`：默认 trace 路径尊重 `AIT_TRACE_PATH`；`read_trace` 复用 `read_trace_events`（同锁、保序）。
- `tests/test_api_llm.py`（新）：17 个离线测试（.env、组件模式、脱敏、trace sink 并发/读序、server --help、fake provider 经 `create_app` 的 SSE + `/api/trace` 端到端）。
- `docs/llm-setup.md`、`README.md`：`.env` 自动加载优先级、组件模式、trace 字段/路径、CLI 与 Dev 回退行为。

### 环境优先级与组件选择
- `.env`：仓库根 `.env`；已存在 shell 环境变量 > `.env`（即使是空串也不覆盖）。
- 模式优先级：`create_app(components=...)` / `--components` > `AIT_COMPONENTS=auto|llm|dev` > `AIT_DEV_COMPONENTS=1`（→dev）> `auto`。
  - `auto`：配置完整 → 真实 LLM；缺失/构建失败 → Dev + warning。
  - `llm`：缺失或构建失败 → `ComponentConfigError`（不静默回退）。
  - `dev`：强制 Dev。
- LLM 配置检查：key（`LLM_API_KEY`/`OPENAI_API_KEY`）、base URL（`LLM_BASE_URL`/`OPENAI_BASE_URL`）、model（`LLM_MODEL`/`OPENAI_MODEL`）全部非空。
- trace 路径：`trace_path` 参数 / `--trace-path` > `AIT_TRACE_PATH` > 仓库根 `trace.jsonl`；LLM sink 与 `/api/trace` 同路径。

### 测试
- `.venv/bin/python -m unittest tests.test_api_llm -v`：17 tests passed。
- `.venv/bin/python -m unittest discover -s tests -q`：281 tests OK（`test_web_smoke` 会改动 tracked `data/ch23_legacy.sqlite`；已仅恢复该文件，当前无残留改动）。
- 覆盖：.env 解析/不覆盖/缺失文件、create_app 自动加载、auto 正常/回退告警、llm 失败快速报错且 key 被脱敏、dev 强制与优先级、OPENAI_* 回退、trace 时间戳/cost 默认/脱敏/并发写/读取顺序、`/api/trace` 端到端返回 components + explain_plan + explain 事件（tokens/latency/cost/purpose/trace_id/prompt_hash/ts，无 key/prompt 原文）。

## 真实 provider 冒烟（2026-12-21）

配置：通过 `.env` 自动加载（key 未打印）；`--port 8103 --db /tmp/ait_real_smoke.sqlite --dev-credits 10 --components llm --trace-path /tmp/ait_real_trace.jsonl`；测试后已停 server 并清理全部临时文件。

- 结果：成功（`ok=true`，无 HTTP 5xx/SSE error/turn error，trace/log 中未出现 API key）。
- 组件：`components` 事件 `selected=llm, mode=llm, provider=openai-compatible, model=deepseek-flash`。
- 到达流程（有界，8 次 LLM 调用）：
  1. dev-login / me / open lesson（`les_1`，v1）
  2. `start` → planner + explain 流式 segment 1（1048 字符）→ prompt `continue`
  3. `continue` ×4：3 次继续流式讲解（920 / 708 / 700 字符）+ 最后 1 次无流式切到 example prompt（v6）
  4. example prompt `iv_1`（short_text）→ `skip` → practice prompt `iv_9`（numeric，字段 R/P/W）
  5. `hint` → 提示 148 字符（hint_level=1）
  6. `question`（"为什么功率可以用 P=VI 来计算？"）→ followup 流式 209 字符，并回到 practice prompt
  7. `submit` `{R: "4.0", P: "36", W: "8640"}` → feedback prompt `verdict=correct, detail=全部正确`，反馈 112 字符
- 未继续到 summary（按预算停在 practice feedback + hint + followup）。
- Trace 汇总（8 条 `llm_call`，0 error，0 fallback）：
  - 调用分布：`explain_plan` 1、`explain` 4（stream）、`hint` 1（complete）、`followup` 1（stream）、`feedback` 1（complete）
  - tokens：prompt 11215 / completion 6774 / total 17989
  - latency：累计 37753 ms，最大 18261 ms；整段流程墙钟 40.47 s
  - cost：`cost_usd` 全为 `null`（当前 OpenAI 兼容 provider 不计算价格，0 条非空）
- 观察：
  - 讲解 4 段均为真实流式输出；hint/followup/feedback 均非空；numeric 题走规则判分得 `correct`。
  - `explain_plan` 调用 `completion_tokens=800`、`finish_reason=length`（planner max_tokens 上限 800），存在 JSON 被截断后走确定性分段兜底的风险；4 段讲解与兜底分段数量一致，但仅凭 trace 无法确认是 LLM 分段还是兜底。建议后续提高 planner max_tokens / 记录 JSON 解析失败（非本任务 owned 范围）。
  - `cost_usd` 需后续按模型价格表计算；目前 trace 字段已预留并统一为 null。
  - 未跑实时前端 Vite 代理检查（HTTP/SSE 流程已覆盖）。

## 残余问题 / 下一步
- planner `max_tokens=800` 截断（见上）；`LLMGateway` 只记录 raw complete 调用，不记录 `complete_json` 解析失败事件（需改 `llm/gateway.py` 或 planner 元数据，本任务未改 graph/gateway 语义）。
- cost_usd 计算（价格表/环境变量）尚未实现。
- 完整走完 9 KP 到 summary 的真实冒烟成本更高，本次按预算未执行。
