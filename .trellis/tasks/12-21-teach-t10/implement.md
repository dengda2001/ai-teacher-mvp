# T10 implement

1. 新增 `app/import_review.py`：规则集、`evaluate_item`、checksum、review/provenance 结构、队列报告与 DB 查询。
2. `app/seed.py`：先评估题目再按自动通过数算 KP 阈值；写入自动/待审状态、provenance.review、review_note/reviewed_at/reviewed_by=NULL；保留同 checksum 的教师决定；支持 `--report` 和 CLI 队列摘要；新增旧库 `migrate_legacy_review`；调整 `retire_legacy_drawing` 匹配新旧状态。
3. `data/rules/practice.json`：给 Q20/Q21/Q22 声明 `review_flags: ["intermediate_fields"]`；`infra/item_rules.py` 兼容新旧 review_note。
4. `app/course_import.py`：复用评估器，写入自动通过/待审状态与报告计数（章节仍 draft）。
5. `api/service.py`：现有库启动时迁移旧种子审核状态。
6. 测试：新增 `tests/test_import_review.py`；更新 `tests/test_seed_sqlite.py`（状态、阈值、选择、重导保留历史与 Q5、旧库迁移、报告）；按新契约更新 `test_full_chapter_sqlite.py`、`test_hint.py`、`test_api_bff.py` 水加热题前置批准。
7. 文档：更新 `docs/contracts.md` §5 与 `docs/question-bank.md`；PRD 追加验证记录；不勾选仍开放的 ch23 人工验收框。
8. 验证：`unittest discover -s tests` 与 `python -m app.eval`。
