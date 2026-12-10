# T2 Graph 核心

## Goal

**dd 自己写**教学 graph 的核心逻辑：节点、边、路由、`decide`、状态转移、转移测试。Claude 只给自然语言提示、签名/fixture 和 review，不代写 graph 逻辑。

## Requirements

- 按 `docs/graph-handoff.md` 实现节点：`begin`、`prepare`、`review_prev`、`review`、`review_grade`、`explain_kp`、`worked_example`、`example_grade`、`example_solution`、`practice/ask_check`、`grade`、`student_turn/followup_agent`、`decide`、`finish_kp`、`next_kp`、`summary`。
- **per-lesson thread**：`thread_id = student_id:chapter_id:lesson_session_id`；下一节新 thread，上一节 summary 从 `student_memory` 读。
- **review 一题一题出**：`review_items[review_index]` → `review_grade` → 还有题回 `review`，否则 `review_done=True` → `explain_kp`。
- **判分拆开**：`review_grade` / `example_grade` / `grade` 共享 `grade_item()`；`review` / `worked_example` 只做 interrupt。
- **student_turn**：`last_node` 静态表决定 question/continue/retry 落点；`pending_question` 传给 `followup_agent`；优先用 `Command(goto=...)`。若改用条件边，必须补 `last_action`。
- **submission**：review/example/practice 共用当前提交；`current_item_version_id` 是当前交互 item；判分后清空。
- `decide` 纯代码，不调用 LLM；`last_verdict` 里有 verdict/level/evidence_n；阈值用 `assessment_mode/threshold/min_evidence`。
- `summary` 只表示本节结束；章节状态从 `v_chapter_progress` 读。

## Subtasks

| ID | 任务 | 交付物 | 验收 | 估算 |
|---|---|---|---|---:|
| D1 | 骨架 + 课次级入口 | `graph.py`、`begin`、`prepare`、`review_prev`、state 默认值、per-lesson thread | 新 thread 能初始化；resume 同一 lesson；章节完成能跳 summary | 2–3h |
| D2 | 复习逐题循环 | `review`、`review_grade`、`review_items/index/deadline` | 两题逐题出；resume 不重选；source=2 不计 mastery | 2–3h |
| D3 | 讲解 + 例题 | `explain_kp`、`worked_example`、`example_grade`、`example_solution` | 解答先藏；skip 直接 solution；不写 answer | 3–4h |
| D4 | 练习 + 判分 | `practice`、`grade`、`submission`、`answer_attempt` | 多字段提交；首次作答才计 evidence；重复提交幂等 | 2–3h |
| D5 | 追问闸门 | `student_turn`、`followup_agent`、`last_node` 表、`pending_question` | 5 个入口 continue 落点正确；作答前不泄漏；retry 同题 | 3–4h |
| D6 | 路由 + 收尾 | `decide`、`finish_kp`、`next_kp`、`summary`、time_check | 达标/重讲/下一 KP/超时四条路径；summary 只结束本节 | 3–4h |
| D7 | 恢复与幂等 | interrupt 重跑、`submission_id`、per-lesson checkpoint、review/practice 重入 | kill→resume 不重复计 evidence；不重选/不重复判分 | 2–3h |
| D8 | 转移测试 + graph eval | 转移测试、graph case、失败路径 fixture | ≥6 个转移 case；能讲清每个节点输入/输出/失败 | 2–3h |

**T2 合计：19–27h**（比旧估算高，因为判分拆节点、复习逐题、per-lesson thread、追问状态都增加了可测边界）。

## Acceptance Criteria

- [ ] 最小闭环 `begin → prepare → review_prev → review → review_grade → explain_kp → worked_example → example_grade → example_solution → practice → grade → student_turn → decide` 跑通 ≥3 KP。
- [ ] 复习逐题：`review_index` 0→1；resume 不重选；`review_grade` 写 `answer(source=2)` 不计 mastery。
- [ ] 5 个 `student_turn` 入口的 continue 落点正确；`pending_question` 能到 `followup_agent`；作答前不泄漏答案。
- [ ] `partial` 按 wrong；`explanation_only` 讲完即过；`needs_judge` 不卡死。
- [ ] resume 同一 active lesson；下一节新 thread；summary 后章节状态仍从视图读。
- [ ] 能向 Claude 讲清每个节点的输入/输出/DB 写入/失败路径/路由理由。

## Non-goals

- 不写 seed/API/前端/LLMGateway（Claude 的 T3–T6）。
- 不做 admin UI/staging/multi_part/DeepAgents。
- 不重写 DB schema；state 删除的旧列迁移留到后续。

## Links

- `docs/graph-handoff.md`（核心提示）
- `docs/teaching-graph.md`
- `docs/contracts.md`
- `db/schema.sql`
