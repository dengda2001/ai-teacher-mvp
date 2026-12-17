# Design · 复习反馈停顿、过期课次结算与 Turn 持久化 schema

## 1. Review feedback gate

- 新增 state 字段 `review_result: dict | None`：
  `{item_version_id, verdict, score, detail, feedback, index, total, has_more}`。
- `review_grade`：
  - 写 `answer(source=DIAGNOSTIC, attempt_no=1)` 与 `answer_submitted` event（不变）；
  - 推进 `review_index = index + 1`，`review_done = not has_more`；
  - 写 `last_feedback=feedback`、`last_submission=submission`、`review_result=...`、`last_node="review_feedback"`、`submission=None`；
  - `Command(goto="student_turn")`。
- `student_turn`：
  - `last_node=="review_feedback"` 时 options 只有 `["continue","question"]`（现有 retry 条件仅 `grade` 满足）。
  - `continue`：若 `review_done` 为 False 且 `review_index < len(review_items)` → `review`，否则 → `review_end`；清 `pending_question`、`review_result`、`last_submission`；不修改 `review_index`。
  - `question` 照常进入 `followup_agent`（last_node 保持 review_feedback）。
  - `retry` 命中现有 `last_node != "grade"` 拒绝逻辑。
- `followup_agent`：
  - `AFTER_FEEDBACK_NODES = {"grade", "review_feedback"}`，`meta.before_answer = last_node not in AFTER_FEEDBACK_NODES`。
  - `FOLLOWUP_REENTER_NODES` 不含 review_feedback → 回答后回 `student_turn` 重新 interrupt 反馈 gate。
  - `llm/teacher.py` 与 `prompts/followup/base.md` 同步把 review_feedback 视为 after-feedback（可讲错因，但不给 retry 邀请）。
- `review`：submit/question 与 timeout 语义不变；submit 时清 `review_result`，新题自循环持久化题号时也清 `review_result`。
- `begin`/`prepare`/`finish_kp`/`next_kp` 清空 `review_result`。

## 2. Overdue settlement & review continue

- `SqliteSessionRepo.expire_stale` 只把 `status=scheduled` 且 `started_at IS NULL`、`created_at + time_budget_s + grace < now` 的课次标 `expired`；不触碰 active 课次。
- `begin`：先 `get_active`；只有没有 active 时才调用 `expire_stale` 并重新查询（清理 scheduled），然后无 active 才报错。overdue active 仍加载，注入 `ends_at_ms`，由 `route_after_begin` 的 `time_check` 路由到 `summary`。
- `summary`：现有 `now_ms >= ends_at_ms` 分支已写 TIMEOUT/lesson_timeout/lesson_summary；测试验证。
- `review` continue：在 deadline 检查之后、payload 构造前，显式 `event.type=continue` 或 interrupt 返回 continue 都返回 `Command(goto="review", update={current_item_version_id, submission=None, review_result=None})` 自循环重出同题（不推进 index）；deadline 检查在事件解析之前，所以到点仍 `review_end` + `review_timeout=True`。

## 3. Schema P9

- `lesson_session` 追加 `version INTEGER NOT NULL DEFAULT 0 CHECK (version >= 0)`、`last_seq INTEGER NOT NULL DEFAULT 0 CHECK (last_seq >= 0)`。
- `turn_idempotency`：
  - `id`, `tenant_id`→tenant, `lesson_session_id`→lesson_session, `action_id`, `turn_id`, `action_payload` JSON, `status`(0=running,1=completed,2=failed), `final_version`, `result_snapshot` JSON(text), `created_at`, `updated_at`。
  - `UNIQUE(lesson_session_id, action_id)`；CHECK status；CHECK completed 必须有 `final_version` 与 `result_snapshot`。
- `turn_log`（append-only，加 UPDATE/DELETE 禁止 trigger）：
  - `id`, `tenant_id`, `lesson_session_id`, `turn_id`, `seq>=1`, `entry_id`, `prompt_id`, `kind`(0=explain,1=followup,2=example,3=practice,4=review,5=summary,6=prompt_snapshot), `payload` JSON, `at_ms`, `created_at`。
  - `UNIQUE(lesson_session_id, seq)`；CHECK kind=6 ⇔ prompt_id 非空、entry_id 为空，kind 0..5 ⇔ entry_id 非空、prompt_id 为空；partial unique entry_id / prompt_id per lesson；索引 `(lesson_session_id, turn_id, seq)`。
- `PRAGMA user_version=2`；`app/seed.py` `SCHEMA_VERSION=2`，required tables 含新表。
- 新增 `domain/enums.py` `TurnStatus` / `TurnLogKind`，docs 枚举映射同步。

## Compatibility / 测试

- 现有 `test_active_session_and_defaults` 调整：active 路径不调用 `expire_stale`；no-active 路径仍调用一次。
- `test_stale_session_expired` 改为验证 active 不被 expire、scheduled stale 被 expire。
- `test_schema` 对象数 17→19（视图仍 1），新增约束测试。
- 全章流程无需识别 review_feedback（无上节 summary 时不会触发复习），但循环 continue 逻辑保持兼容。
