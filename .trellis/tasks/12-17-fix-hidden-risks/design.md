# Design · 修复教学状态与数据一致性隐患

## 1. next_kp 状态重置

- `next_kp` 设置新 `kp_id` 时同时写 `strategy=0, cycle=0`。
- `prepare` 仍保留“同 KP 重讲沿用 state strategy/cycle”的逻辑；新 KP 不再是 same_kp。

## 2. answer 唯一键与跨课次恢复

- `db/schema.sql`：`answer` 唯一键改为 `(student_id, lesson_session_id, item_version_id, cycle, attempt_no, source)`。
- `SqliteAnswerRepo.insert` 冲突回退查询加 `lesson_session_id`。
- `prepare`：当选中行是当前 KP 且 state 没有该 KP 的 strategy/cycle（新 lesson 新 thread）时，从 `kp_progress` 的 `cycle/strategy` 恢复；新 pending KP 仍为 0/0。

## 3. 单事务 step 提交与事件

- 在 `domain/repositories.py` 增加可选 `StepRepo` 协议与 `Repos.steps` 默认 None，兼容现有替身。
- `SqliteStepRepo.commit_practice_answer()`：单事务内写 answer、重算并 upsert kp_progress、写 `answer_submitted` event；`SqliteStore` 暴露 `commit_step` 兼容入口。
- `grade` 优先调用 `repos.steps.commit_practice_answer`，无 steps 时保留原分步路径（测试替身兼容）。
- `practice` hint 时写 `hint_used` event；`review_grade` 也写 answer_submitted event；扩展 `EventName` 枚举。
- summary 的 memory 写入失败不外抛，保证 session/event 收尾（顺带修复审查发现的契约不一致）。

## 4. memory 合并

- `MemoryRepo.upsert`：
  - `kind=3`（lesson_summary）同内容重复写保持 `evidence_count` 幂等；
  - 其他 kind 同内容重复观察累加 `evidence_count`；
  - 内容变化时 `evidence_count` 用新值；
  - `confidence = MAX(old, new)`；
  - 已 confirmed(status=1) 的记忆不被非 admin（source!=2）写入降级。

## 5. review_prev 排除当前 KP

- `review_prev` 读取 `state.kp_id` 作为当前 KP，过滤 `weak_kp_ids` 和候选 item；只剩当前 KP 时 skip。

## 6. memory pack 分类限额

- `SqliteMemoryRepo.load_pack(kp_id, limit)` 分类查询再合并：
  - 当前 KP 条目（若有 kp_id）：按 limit 余量取；
  - 最近最多 2 条 lesson_summary；
  - confirmed 偏好最多 min(3, 余量)；
  - 去重排序返回最多 limit 条。
- `kp_id is None` 时至少保证最近 summary 在前。

## 7. 时间盒

- `review_prev` 的 deadline = `min(now+5min, ends_at_ms)`（ends_at_ms 存在时）。
- graph wrapper 在 `review`、`review_grade`、`explain_kp`、`worked_example`、`example_grade`、`example_solution`、`practice`、`student_turn`、`followup_agent`、`next_kp` 入口检查 `time_check(state, now_ms=now())`；到点返回 `Command(goto="summary", update={"pending_question": None, "submission": None, "last_feedback": "本节时间已到，进入总结。"})`。
- `review` 节点本身在 lesson 到点时也直接 summary。
- `next_kp` wrapper 到点时 summary，不 mark 下一 KP current。

## 8. interrupt 前持久化 current_item_version_id

- `worked_example` / `practice`：在 `event is None` 且 `state.current_item_version_id != 选定 version_id` 时，返回 `Command(goto=<自身节点>, update={"current_item_version_id": version_id, ...})`，下一轮进入再 interrupt；已有 explicit event 的单元测试路径保持原行为。
- `review`：event is None 且当前题号未持久化时同样先自循环写 `current_item_version_id`；有 event 的路径在 Command update 中保留题号；同时补 review 追问上下文。
- 补图级测试：interrupt 时 checkpoint state 含当前题号；等待期间插入答案/改题库后 resume 仍判原题。
