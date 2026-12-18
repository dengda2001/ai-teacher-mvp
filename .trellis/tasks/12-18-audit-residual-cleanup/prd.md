# 复核残留清理

## Goal

修复最终复核发现的非阻塞残留：review_feedback/review_end 清理 `current_item_version_id`、前端文档/类型/原型精度问题（`start` 为适配层动作、review q_id 来源、`attempt.max=1`、`prompt_id` 轮换、归档路径）、幂等/持久化/到期边界文档措辞等；补定向测试与校验。

## Requirements

- `runtime/teaching/nodes.py`：`student_turn` 在 `last_node=="review_feedback"` 且无更多复习题（路由 `review_end`）时清 `current_item_version_id: None`；同步清理 `review`/`review_grade` 走 `review_end` 的其他路径；补定向回归测试（含图级 explain 阶段追问不注入旧 review item）。
- 文档准确描述 review 反馈门 review deadline 到期行为（`continue` 与 `question`）、幂等落库实际语义（确定性 `submission_id` + 忽略重复/首次写入为准、`event` 为 `INSERT OR IGNORE`）、过期结算崩溃窗口、`turn_idempotency.turn_id`/`turn_log` 约束与 payload 额外字段、开课事务 `lesson_session.version=1`、`last_detail`/review `attempt={current:1,max:1}`、review `q_id` 来源与 `score` 不使用、`start` 为适配层动作非 `EventType`、归档任务路径。
- 原型 `docs/prototypes/student-interaction.html`：hint 与 followup 完成时保持 `question_id`/输入值/提示不变，同时生成新 `prompt_id`；`node --check` + Playwright 快速验证。
- 不改动并发兄弟代理负责的路径（api/**、frontend/**、domain/repositories.py、infra/sqlite/repos.py、db/schema.sql、pyproject/uv.lock、app/*）。

## Acceptance Criteria

- [x] 图级/节点级回归测试覆盖 `review_feedback` 完成后 `current_item_version_id` 清理，explain 阶段追问教师 state 不含旧 review item。
- [x] `docs/frontend-api.md`、`docs/frontend-contract/types.ts`、`docs/contracts.md`、`docs/teaching-graph.md`、`docs/graph-handoff.md` 精度修订完成且无残留 `last_detail`/错误 `attempt.max=2`/“upsert”误导措辞。
- [x] `frontend/node_modules/.bin/tsc --noEmit --strict --target ES2020 --module ES2022 docs/frontend-contract/types.ts` 通过。
- [x] 定向后端测试（review/review_grade/student_turn/followup_graph/graph_timebox_checkpoint）通过。
- [x] 原型脚本语法检查与 Playwright hint/followup `prompt_id` 轮换验证通过；视觉无变化，无需重拍截图。
- [x] 未修改兄弟代理负责路径；fixtures 无需修改。

## Notes

- 轻量任务保持 PRD-only；完成后在 `task.json` 记录 notes 与 completedAt。
