# T3–T6 外壳

## Goal

Claude 写教学内核的外壳：seed/import、LLM Gateway/tools/obs、API/BFF、前端。**不写 graph 核心**。

## Requirements

### T3 seed/import

- 从 `lesson_struct.json`（58 blocks）导入，不用旧库 9 个压平 block。
- 按 KP 可用题量设 `threshold/min_evidence`；grid/rcd explanation_only；加可达性测试。
- 多值 numeric `answer_spec`；`item_version.status=4, is_current=1`。
- 17 表 + 1 视图；幂等。

### T4 LLM Gateway/tools/obs

- `llm/types.py`：`RunContext` / `LLMRequest` / `LLMResponse`。
- `llm/gateway.py`：Observe → Reliability → Provider。
- `tools/readonly.py`：Trace → Allowlist → Schema → Timeout → Tool；错误转 `ToolResult`。
- `runtime/obs.py`：trace schema + `TraceContext`；不写完整 prompt。

### T5 API/BFF

- FastAPI：`POST /api/session`、`POST /api/step`、`POST /api/resume`、`GET /api/state`、`GET /api/hint`、`GET /api/trace`。
- dev 登录/seed 用户；`sid`；SSE 可选。
- 不写 graph 逻辑；调用 dd 的 graph。

### T6 前端

- 学生端：回顾、讲解、例题、练习、反馈、提示按钮、追问输入、计时/续学。
- 多字段 numeric；short_text；不提前显示答案。
- Playwright 跑通全流程。

## Acceptance Criteria

- [ ] `python -m app.seed ch23` 幂等；计数正确；阈值可达测试通过。
- [ ] 4 类失败测试：retry/timeout_fallback/cost_cap/tool_denied。
- [ ] API 冒烟通过；session/step/resume/state/hint/trace 可用。
- [ ] Playwright 跑通“回顾→讲解→例题→练习→反馈→追问→下一 KP”。
- [ ] 不修改 graph 核心；接口变化先与 dd 对齐。

## Links

- `docs/architecture.md`
- `docs/prd.md`
- `docs/contracts.md`
- `db/schema.sql`
- `docs/m1a-task-plan.md`
