# T08 恢复判分与结果同步

P2 · 前置任务 [T07](../archive/2026-12/12-21-teach-t07/prd.md) · [任务表与公共验收](../../../docs/teaching-backlog.md) · [设计](../12-21-teaching-quality/design.md)

## 目标与入口

service、repos、view、Dock。原提交幂等重判，重算证据，反复失败可转复核。

## 验收

- [x] 超时后刷新再判，成功只记一次，重复请求不增费用或证据。持续失败显示待复核并保留原答。
- [x] 按任务表执行相关验证，记录复现条件、结果与未验证项。

## T07 衔接说明（实现前先看）

- T07 待判记录：`answer.source=0 (practice)` 且 `verdict IN (2 needs_judge, 4 error)`；唯一键沿用确定性 `submission_id`，`SqliteAnswerRepo.get_by_submission_id` / `list_pending(..., source=0)` 可找回原提交。
- 重判成功重算 evidence 时必须按 `item_version_id` 去重：待判题可能在下节课被重新出题并产生新的 answer 行（同一 item/cycle/attempt/source、不同 `lesson_session_id`），旧 pending 行重判后不能和新行重复计证据。
- 旧 pending 行在 T08 重判/转待复核前会一直让 `decide` 保持 KP `current`；成功只记一次，重复请求不重复调用判分/不增费用；持续失败转待复核并保留原答。

## 验收结果

学生主动重判复用原答和原题版本。已覆盖刷新、并发重复请求、所有权、跨课同题去重、重判后过关、历史进度冻结、旧库增量升级与失败转复核。Chrome 模拟课堂通过成功和待复核流程。联合验证通过 455 项单测、33 个离线评测场景及前端 lint/build，保留既有 markdown.tsx Fast Refresh 警告。未调用付费模型，未做真实学生试用。
