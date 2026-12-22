# T30 通用题目与小问数据模型

P0 · 前置任务 10

## 验收

- [x] 定义带分值的小问规格与公开投影，拒绝重复键、非法分值和未知类型。

## 本轮结果

新增 domain/multipart.py、api/multipart.py。按白名单输出学生输入规格。覆盖非法分值、重复字段、越界选项和不支持题型。

全量回归通过 403 项后端测试、33 项教学评估和前端构建。详见 docs/contracts.md 与 docs/question-bank.md。
