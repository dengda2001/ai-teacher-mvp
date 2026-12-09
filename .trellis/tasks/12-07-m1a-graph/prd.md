# T2 Graph 核心

## Goal

**dd 自己写**教学 graph 的核心逻辑：节点、边、条件路由、`decide`、状态转移、转移测试。Claude 只给自然语言提示和 review，不代写。

## Requirements

- 按 `docs/graph-handoff.md` 实现节点：`begin`、`prepare`、`review_prev`、`review`、`review_grade`、`explain_kp`、`worked_example`、`example_grade`、`example_solution`、`practice/ask_check`、`grade`、`student_turn/followup_agent`、`decide`、`finish_kp`、`next_kp`、`summary`。
- 外层 LangGraph 固定图；`decide` 是纯代码，不调用 LLM。
- `explain` 可使用 `create_agent` + middleware；`grade`/`feedback` 用 `LLMGateway`。
- 学生随时提问：`question` 事件 → `student_turn` → `followup_agent` → `student_turn`；`last_node` 静态表决定落点；先不设次数上限。
- 4 个转移测试：首题对也问完；首题错重讲后能过；全错两次 abandoned；needs_judge 不计证据。
- `summary` 只表示本节结束；下一节同 thread 重入 START。

## Acceptance Criteria

- [ ] 最小闭环 `begin → prepare → explain → practice → grade → decide` 跑通 ≥3 KP。
- [ ] 4 个转移测试通过。
- [ ] resume 同一 active lesson；END 重入按 W2 spike 结论。
- [ ] `partial` 按 wrong；`explanation_only` 讲完即过；`needs_judge` 不卡死。
- [ ] 学生作答前提问不泄漏答案；feedback 后追问不改 verdict。
- [ ] 能向 Claude 讲清每个节点的输入/输出/失败路径。

## Non-goals

- 不写 seed/API/前端/LLMGateway（Claude 的 T3–T6）。
- 不做 admin UI/staging/multi_part/DeepAgents。

## Links

- `docs/graph-handoff.md`（核心提示）
- `docs/teaching-graph.md`
- `docs/contracts.md`
- `db/schema.sql`
