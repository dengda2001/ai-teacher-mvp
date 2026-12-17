# Implement · 复习反馈停顿、过期课次结算与 Turn 持久化 schema

- [x] 1. `state.py` / `nodes.py`：`review_result` 字段、review_grade → student_turn(review_feedback)、student_turn continue/question/retry、followup visibility、review continue、清空逻辑。
- [x] 2. `llm/teacher.py` + `prompts/followup/base.md`：review_feedback 按 after-feedback 处理。
- [x] 3. `repos.py` / `nodes.begin` / `domain/repositories.py`：expire_stale 语义与 begin 先取 active；过期 active 可结算。
- [x] 4. 更新 `tests/test_review.py`、`test_review_grade.py`、`test_student_turn.py`、`test_followup.py`、`test_followup_graph.py`、`test_begin.py`、`test_seed_sqlite.py`、`test_graph_timebox_checkpoint.py`、`test_contracts.py`；新增图级测试。
- [x] 5. `db/schema.sql`：2 新表 + lesson_session 两列 + checks/indexes/triggers + user_version=2；`app/seed.py` schema 版本/required；`domain/enums.py`。
- [x] 6. `tests/test_schema.py` 表数量 19 与约束测试。
- [x] 7. 文档：`docs/teaching-graph.md`、`docs/graph-handoff.md`、`docs/contracts.md`、`docs/architecture.md`。
- [x] 8. 运行 `.venv/bin/python -m unittest discover -s tests -q` 全量 + 目标测试；记录结果。

验证结果：
- 目标子集：99 tests OK（review / review_grade / student_turn / followup / followup_graph / begin / seed_sqlite / graph_timebox_checkpoint / schema / full_chapter_sqlite）
- 全量：`230 tests OK`
- 备注：`tests/test_web_smoke.py` 修改了 tracked `data/ch23_legacy.sqlite`（未回滚，按指示保留）；`data/ch23.sqlite` 未重新 seed，下次 `seed_ch23` 会因 `user_version=2` 重建。
