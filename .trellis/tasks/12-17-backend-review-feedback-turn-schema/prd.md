# 复习反馈停顿、过期课次结算与 Turn 持久化 schema

## Goal

按批 1 已对齐决策补齐后端教学图与数据结构：

1. 复习题提交判分后暂停在 review feedback gate，学生看完反馈后再继续/提问；不提供 retry、不改 mastery。
2. 超过 40 分钟（含 >60s grace）的 active 课次不被静默过期，仍可 resume 并走 `summary` 以 timeout 收尾；review prompt 收到 `continue` 时不再报错。
3. 主 schema 增加适配层所需的幂等记录与 append-only turn log 表，为后续 API/BFF 持久化与回放打基础；本次不实现 adapter。

## Requirements

### 1. Review feedback pause

- `review_grade` 判当前复习题后写 answer(source=DIAGNOSTIC)、event，并在 state 中保存 `review_result` 与 `last_feedback`；推进 `review_index` / `review_done`。
- 判分后进入 `student_turn`，`last_node="review_feedback"`；interrupt payload 为 `{type:"student_turn", last_node:"review_feedback", options:["continue","question"]}`（无 retry/hint）。
- `continue`：还有复习题 → 进入下一道 `review`（不重复推进 index）；没有 → `review_end`（join 后进入 `explain_kp` 流式讲解）。
- `question`：`followup_agent` 按 after-feedback 可见性回答（与 `grade` 相同），回答后回到 `student_turn`（`review_feedback` 不在 `FOLLOWUP_REENTER_NODES`），重新停在 review_feedback gate。
- `retry` 在 `review_feedback` 被拒绝；复习不写 `kp_progress` / mastery，answer source 保持 DIAGNOSTIC。
- 更新 state / begin / prepare / finish/next 清理逻辑，以及 `docs/teaching-graph.md`、`docs/graph-handoff.md`、`docs/contracts.md`。

### 2. Overdue lesson settlement & graceful review continue

- `begin` 在 active 课次过期时仍可加载（不静默过期）；`route_after_begin` 的 `time_check` 为 false → `summary`。
- `summary` 在 `now_ms >= ends_at_ms` 时以 `ended_reason=TIMEOUT` 结束 session、写 `lesson_timeout` 事件和 `lesson_summary` memory。
- `expire_stale` 不再静默过期 overdue active 课次（只清理未开始的 stale scheduled 课次），保持同学生同章唯一 active 不变量；GET/恢复语义支持直到 summary 结算。
- `review` 收到 `continue`：未到 deadline 时无害地重新出同一道题（不推进 index / 不换题）；到 deadline 仍走 `review_end` + `review_timeout=True`。`submit`/`question` 行为不变，其它未知事件仍报错。
- 更新相关文档与测试。

### 3. Persistent turn schema (P9)

- 在 `db/schema.sql` 增加 2 张适配层表：
  - `turn_idempotency`：`(lesson_session_id, action_id)` 唯一，含 turn_id、action payload JSON、status(running/completed/failed)、final_version、completed 回放 snapshot、timestamps。
  - `turn_log`：append-only，每 lesson `seq` 唯一递增，含 turn_id、entry_id/prompt_id、entry kind、JSON payload、at_ms；覆盖 timeline 条目与 prompt 快照。
- `lesson_session` 增加 `version` 与 `last_seq` 计数器列（additive）；schema 对象：19 表 + 1 视图，`user_version=2`。
- 更新 `app/seed.py` 的 schema 检查/版本、`tests/test_schema.py` 对象数量与约束测试、`docs/contracts.md`（及 `docs/architecture.md` 必要同步）。

## Constraints

- 不破坏现有 17 张表定义（只 additive 加列/加表）；不实现 API adapter。
- 不修改 `docs/frontend-api.md`、`docs/frontend-contract/**`、`docs/prototypes/**`。
- 不 git commit/push；不 revert 不相关改动。
- 全量测试 `.venv/bin/python -m unittest discover -s tests -q` 通过。

## Acceptance Criteria

- [ ] 新增/更新图级测试覆盖 review feedback gate（payload、continue 下一题/最后题、question after-feedback 回 gate、无 retry、无 mastery 变更、source=2）。
- [ ] 全章离线流程测试仍通过。
- [ ] 过期 active 课次结算测试：begin 不抛错、continue/resume → summary、ENDED+TIMEOUT、lesson_timeout event、lesson_summary memory。
- [ ] review continue 边界测试（deadline 前/时）。
- [ ] schema 表数量/约束/枚举测试更新并通过。
- [ ] 文档同步，测试全绿。
