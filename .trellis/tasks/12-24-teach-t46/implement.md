# T46 实施顺序

1. 从 tests/test_eval_runner.py、tests/test_full_chapter_sqlite.py 建立基线，按 PRD 每条验收补充失败样例。
2. 按 design.md 接入现有链路，保留旧数据读路径。
3. 按[总体验收](../12-24-teaching-general/implement.md)回放两科，记录差异和回退结果。
