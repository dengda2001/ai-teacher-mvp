# 修复教学状态与数据一致性隐患

## Goal

修复审查确认的 8 项教学状态、数据一致性与时间盒隐患，并补齐回归测试，为 T5 API/BFF 接入打基础。

## Requirements

1. `next_kp` / 进入下一个 KP 时显式重置 `strategy=0, cycle=0`，避免上一个 KP 的重讲状态泄漏。
2. `answer` 唯一键包含 `lesson_session_id`，跨课次重做同一题不会静默丢弃新作答；跨课次继续同一 current KP 时恢复 `kp_progress` 的 `cycle/strategy`。
3. 实现单事务 step 提交（answer + kp_progress + event），失败整体回滚；补齐关键教学事件落库（至少 answer_submitted / hint_used / lesson 结束）。
4. 修复 memory `evidence_count` 合并语义与 confidence/status 覆盖规则，同时保留 lesson_summary 幂等。
5. `review_prev` 排除当前正在教学的 KP，避免上节复习与本节 practice 出同一题。
6. `MemoryRepo.load_pack` 按类别限额：当前 KP 记忆、最近 1–2 条 lesson_summary、confirmed 偏好分别取，不被 summary 挤占。
7. 40 分钟时间盒在交互节点/resume 入口生效：到点直接 summary，不继续出新例题/练习题；review deadline 不超过 lesson `ends_at_ms`；到点 `next_kp` 不提前标记下一 KP current。
8. `worked_example` / `practice` / `review` 在 interrupt 前把 `current_item_version_id` 持久化到 state/checkpoint，resume 不换题，review 追问有当前题上下文。

## Constraints

- 不破坏现有对外契约与测试行为；需要改 schema/契约时同步更新 `db/schema.sql` 和 `docs/contracts.md`。
- 保留现有 177+ 测试通过，并为每项补回归测试。
- 本地 `data/ch23.sqlite` 需按新 schema 重新 seed 或迁移。

## Acceptance Criteria

- [ ] 新增/更新测试覆盖 8 项问题，全部通过。
- [ ] `uv`/`.venv` 下 `python -m unittest discover -s tests` 全部通过。
- [ ] `data/ch23.sqlite` 与 `db/schema.sql` 同步。
- [ ] 文档与实现一致。
