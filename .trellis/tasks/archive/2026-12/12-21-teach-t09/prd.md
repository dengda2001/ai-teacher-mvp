# T09 教材目录与版本清单

P0 · 前置任务 无 · [任务表与公共验收](../../../../../docs/teaching-backlog.md) · [设计](../../../12-21-teaching-quality/design.md)

## 目标与入口

先核对 ai-teacher-extract 已有清单与本地教材，复用现有结果，按来源、学科、章节、版本和校验值去重，标记待审文件。

## 验收

- [x] 重复执行结果稳定，缺章、合章、候选副本单列。ch23 与仓库源文件可核对，不把下载目录写死。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## 2026-12-21 verification

49 HTML files mapped to 48 canonical chapters. Identical real-number copy tracked. Two builds matched byte for byte. See [review snapshot](../../../../../docs/question-bank.md). Backend suite passed 353 tests. Offline eval passed.
