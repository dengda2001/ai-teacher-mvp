# 实施顺序

1. 检查 docs/question-bank.md 的导出物和 data/pilots/financial-maths.json。记录干净检出所缺输入、获取方式和可复现命令。若需独立导出仓库变更，先给出本仓库兼容路径与阻塞证据。
2. 参考 tests/test_course_import.py、tests/test_seed_sqlite.py 补齐 PRD 中的正反例。
3. 按 [交接流程](../12-24-teach-t43/implement.md) 执行、留证、收尾。

交给下一项的材料为原文到单元的对照表、兼容读取测试和下一项可消费的夹具。
