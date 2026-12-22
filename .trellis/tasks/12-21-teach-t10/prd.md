# T10 题目与讲义导入契约

P0 · 前置任务 [T09](../archive/2026-12/12-21-teach-t09/prd.md) · [任务表与公共验收](../../../docs/teaching-backlog.md) · [设计](../12-21-teaching-quality/design.md)

## 目标与入口

app/seed.py、docs/contracts.md、tests/test_seed_sqlite.py。拆出内容包校验，保留来源定位、图表、题型、答案、评分点与审核状态。

## 验收

- [ ] ch23 对齐 9 个可教点、8 例题、14 道原练习，逐题核对小问和评分能力，缺答案、漏评或无法渲染的题进入待审。重复导入不覆盖历史作答。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## 2026-12-21 verification

Review-only import complete for 48 chapters. 1,276 records with source and review flags. Q06/13/21 scoring gaps tracked in T29. Manual per-part review still open. See [review snapshot](../../../docs/question-bank.md). Backend suite passed 353 tests. Offline eval passed.

## 2026-12-22 review snapshot

Rebuilt V2 from 48 chapters, 1,276 practice candidates and 452 examples. Added separate location and proposed skill links, visual provenance and review queues. 244 exercises still need specific skill assignments. See [V2 contract](../../../docs/question-bank.md).

## 2026-12-22 V3 verification

V3 has 141 rule-assisted and 84 agent-assisted classification proposals out of 244 unresolved exercises. 19 remain unassigned. 284 proposed criteria across 157 exercises are linked to source evidence, pending teacher review. See [V3 report](../../../docs/question-bank.md). 383 backend tests and 33 offline evaluations passed.
