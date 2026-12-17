# Implement · 修复教学状态与数据一致性隐患

- [x] 1. `next_kp` 重置 `strategy/cycle` + 测试
- [x] 2. `answer` 唯一键加入 `lesson_session_id`；schema/docs/repo；跨课次恢复 cycle/strategy + 测试；重新 seed 本地 DB
- [x] 3. `StepRepo` / `SqliteStepRepo` / `commit_step`；grade 单事务；event 落库；summary memory 失败兜底 + 测试
- [x] 4. memory upsert 合并语义修复 + 测试
- [x] 5. `review_prev` 过滤当前 KP + 测试
- [x] 6. `load_pack` 分类限额 + 测试
- [x] 7. 时间盒检查覆盖交互节点/resume/next_kp；review deadline 与 ends_at 取 min + 测试
- [x] 8. worked_example/practice/review interrupt 前持久化 current_item_version_id + 图级测试
- [x] 9. 全量测试通过；更新 docs；检查 git diff
