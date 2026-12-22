# T02 多字段提交保护

P1 · 前置任务 [T01](../12-21-teach-t01/prd.md) · [任务表与公共验收](../../../../../docs/teaching-backlog.md) · [设计](../../../12-21-teaching-quality/design.md)

## 目标与入口

service、Dock、controller、api/contract.ts（前端）。共享输入错误结构，保留草稿，明确单位和漏填项。

## 验收

- [x] 只填 R 时提示 P 和 W，直接请求同样拦截。格式失败不写 answer、不消耗首次机会，修正后只产生一次记录。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## 2026-12-22 V3 verification

Required fields are enforced by the controller, form and API. Invalid submissions stay on the same version. Frontend lint and build passed. No manual browser session. See [V3 report](../../../../../docs/question-bank.md). 383 backend tests and 33 offline evaluations passed.
