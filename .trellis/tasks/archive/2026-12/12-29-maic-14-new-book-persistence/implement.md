# MAIC14 执行计划

1. 创建并检查 `data/openmaic.local/`，确认 `*.local` 忽略和目录权限。
2. 执行两轮 `python -m app.openmaic_new_book --db ... --report ...`，保存 stdout 脱敏统计。
3. 只读查询 review.sqlite 的表结构与章节路径/sha256，和 New Book 49-file manifest 做集合差集；不复制源库、不修改源库。
4. 写入 `research/verification.md`，仅含统计、差集、权限、Git 检查与限制。
5. 创建 MAIC15–18 规划任务，建立父子关系并写入各自 PRD/设计/执行计划；不提前实现后续功能。
6. 执行 Git diff 检查，确保只提交任务规划与脱敏证据；完成后归档 MAIC14。
