# Design — M1a 教学内核

## 1. 边界

- 外层：LangGraph 固定教学图（deterministic control plane）。
- 内层：`explain` 可用 `create_agent` + middleware；`grade`/`feedback` 用 `LLMGateway` 单次调用。
- 领域状态外置：`kp_progress`、`answer`、`student_memory`、`lesson_session`；checkpoint 只放执行态。

## 2. 分工

- Claude：schema/contracts、seed、repositories、API、前端、LLMGateway/tools/obs、eval。
- dd：graph 节点、边、路由、`decide`、状态转移、转移测试。
- 交接：Claude 给 `TeachingState`、protocols、节点签名、`LessonPlan`；节点内部 `NotImplementedError` + 中文注释；dd 写逻辑。

## 3. 数据/状态

- 17 表 + 1 视图；内容全局、学习/交易带 tenant_id。
- `kp_progress`（progress+mastery 合并）；`student_memory`（长期记忆）；`v_chapter_progress`（gate）。
- `summary` 只表示本节结束；下一节同 thread 重入 START；`chapter_complete` 从视图读。

## 4. 记忆

- 四层：working（checkpoint）、teaching、episodic、profile。
- 读：`prepare` 取当前 KP + 最近 lesson_summary + confirmed 偏好。
- 写：`finish_kp`/`summary`；`llm_inferred` 默认 proposed；不存原始聊天/PII。

## 5. Eval

- LangSmith 可选；本地 YAML/JSON 为 source of truth。
- `python -m app.eval` 出 pass rate/cost/latency；4 类失败 case（retry/timeout/cost/tool_denied）。
- graph 转移 case 由 dd 补；memory/followup case 由 Claude 写。

## 6. 风险

- 时间：M1a 58–78h vs 35–50h；砍线见 `docs/m1a-task-plan.md`。
- LangGraph END/interrupt：W2 spike；不行改 per-lesson thread。
- 记忆质量：confidence/status/evidence；不能覆盖当前证据。
- 合规：真实数据前 DPIA/consent；LangSmith 脱敏/自托管。

## 7. 参考

- `docs/architecture.md`
- `docs/teaching-graph.md`
- `docs/graph-handoff.md`
- `docs/contracts.md`
- `db/schema.sql`
