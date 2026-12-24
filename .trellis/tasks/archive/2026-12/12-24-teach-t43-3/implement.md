# 实施顺序

1. 先验证读旧快照和迁移回退，再接入新课。保存基线、输入摘要和规则版本供两份首验复用。
2. 参考 tests/test_graph_timebox_checkpoint.py、tests/test_explain_plan.py、tests/test_api_bff.py 补齐 PRD 中的正反例。
3. 按 [交接流程](../12-24-teach-t43/implement.md) 执行、留证、收尾。

交给下一项的材料为版本复用与回退记录、首验所需的同一提交和运行说明。
