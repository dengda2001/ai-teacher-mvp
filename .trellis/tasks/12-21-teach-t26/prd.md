# T26 多人并发与恢复压测

P3 · 前置任务 [T05](../12-21-teach-t05/prd.md)、[T08](../archive/2026-12/12-21-teach-t08/prd.md) · [任务表与公共验收](../../../docs/teaching-backlog.md) · [设计](../12-21-teaching-quality/design.md)

## 目标与入口

api/service.py、repos、scripts、docs/reliability.md。模拟并发开课、SSE 断线、服务重启和预算耗尽。

## 验收

- [ ] 记录延迟分位、锁等待、恢复率与费用。重复扣费和重复证据为零，再决定存储与部署方案。
- [ ] 按任务表执行相关验证，记录复现条件、结果与未验证项。
