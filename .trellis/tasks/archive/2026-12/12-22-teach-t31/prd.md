# T31 可扩展评分引擎

P0 · 前置任务 30

## 验收

- [x] 按小问类型分派，按分值加权，缺答零分、模型异常待复核。

## 本轮结果

DevGrader 和 LLMGrader 统一调用 grade_multipart。按 marks 加权，同组短答去重。离线无法评的文字标为待复核。

全量回归通过 403 项后端测试、33 项教学评估和前端构建。详见 docs/contracts.md 与 docs/question-bank.md。
