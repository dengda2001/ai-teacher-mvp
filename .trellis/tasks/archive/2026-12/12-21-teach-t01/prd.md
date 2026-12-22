# T01 数值输入完整解析

P1 · 前置任务 无 · [任务表与公共验收](../../../../../docs/teaching-backlog.md) · [设计](../../../12-21-teaching-quality/design.md)

## 目标与入口

llm/grader.py、llm/teacher.py、tests/test_llm.py。保留原始算式与自然语言供模型解释，确定性验证运算与单位，无法确认时追问。

## 验收

- [x] 2*3*2 按 12 判，不能按 2 判。第 13 题 25*2、0.05 kA 通过，50/2、50 mA 不得判对。歧义不消耗证据，反馈与判分一致。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## 2026-12-22 V3 verification

Shared numeric parsing and scoring in both teachers. Tested expressions, unit conversion, invalid inputs and unchanged original submission. Full prose derivations and arbitrary units are outside the parser. See [V3 report](../../../../../docs/question-bank.md). 383 backend tests and 33 offline evaluations passed.
