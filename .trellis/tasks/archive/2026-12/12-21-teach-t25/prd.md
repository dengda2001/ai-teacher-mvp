# T25 第二章导入演练

P0 · 前置任务 [T10](../../../12-21-teach-t10/prd.md) · [任务表与公共验收](../../../../../docs/teaching-backlog.md) · [设计](../../../12-21-teaching-quality/design.md)

## 目标与入口

app/seed.py、内容适配器、tests/test_seed_sqlite.py。选择章节模板不同的样本并记录前置关系。

## 验收

- [x] 无需新增章节专用判分分支，章节间题目、进度、课程互不串用。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## 2026-12-21 verification

ch22 and ch24 staged with 20 and 18 questions. Missing ch24 examples flagged. Live multi-chapter progress isolation has not been exercised. See [review snapshot](../../../../../docs/question-bank.md). Backend suite passed 353 tests. Offline eval passed.

## 2026-12-22 review snapshot

ch24 now has 11 recovered worked examples and 18 practice candidates. Only staged records were inspected. See [V2 contract](../../../../../docs/question-bank.md).

## 跨学科演练结果

金融数学样章配置见 data/pilots/financial-maths.json。前置知识为百分数与小数互换、指数运算及等比数列求和，暂作教学说明。隔离库导入 14 个章节节点、10 个教学点、10 道例题、21 道候选练习。例题展示后跳过，每点选一题，15 个数值框实际判分，等比数列文字问模拟判分。另 11 题及付款时间线图示未参与演练。未发布。

Chrome 桌面和手机尺寸下完成选章、切换、续课。API 验证目录不扣费、两个章节扣两次、同章续课不重复扣费、数学结课物理仍进行中、摘要按章读取。405 项后端测试、33 项教学评估、前端 lint 和 build 通过。复现见 docs/question-bank.md。
