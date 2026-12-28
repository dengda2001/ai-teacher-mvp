# MAIC-05语音边界返修验收

## Source

本任务返修并验收已归档任务 `.trellis/tasks/archive/2026-12/12-28-maic-05-voice/prd.md`（语音契约与回退）。原 PRD 的无 key 回退、服务端密钥隔离、TTS/ASR 独立开关、迟到结果丢弃与 `audio-ended` 幂等继续有效；本任务只补强已提交的切段/取消过期与结束状态边界。

## Goal

确保同一课堂实例的语音控制器在切段、取消、迟到回调和结束事件下安全收敛：未知、未开始、过期或锁内的结束事件不得继续播放/推进，并且所有重复事件幂等。

## Scope

- 音频切段与取消过期：新段开始时取消旧段；取消、切场景、超时和迟到结果不得覆盖当前段，也不得触发旧段继续。
- 结束状态门禁：只有当前实例已开始、未过期、与当前段/请求匹配且不处于锁内的 `audio-ended` 才允许继续；未知 request、未开始、过期、已取消、旧场景或锁内结束均拒绝/不继续。
- 幂等：同一 `requestId`/段的重复结束、取消、迟到结果最多产生一次有效继续或状态变更；重试不得重复播放、推进或写教学证据。
- 回退：无 key 或 provider 错误仍回退字幕/原生计时/键盘，不阻断教学；不假定真实 provider key 存在。

## Explicit non-goals

不执行真实 provider/key 网络验收，不新增 provider，不改变课堂教学进度或正式判题，不把播放结束当作 gate 解锁，不修改 MAIC-04 课堂边界。

## Acceptance criteria

- [ ] 新段切换/取消后，旧段迟到结果与结束事件均不继续、不覆盖当前段。
- [ ] 未知、未开始、过期、已取消、旧场景或锁内 `audio-ended` 均被拒绝或安全忽略，且不触发继续。
- [ ] 合法当前段结束最多触发一次继续；重复结束、取消与迟到回调保持幂等且无重复副作用。
- [ ] 无 key/provider 失败仍可字幕/键盘回退；本任务不报告真实 key 验收通过。
- [ ] 证据覆盖状态隔离、过期取消和幂等；不扩展到页面或真实 provider 联调。

## Goal

针对已归档 MAIC-05 语音契约与回退 PRD 的边界返修验收：已提交音频切段/取消过期处理，未知、未开始、过期或锁内结束不得继续，并保持幂等；不进行真实 provider key 验收。

## Requirements

- TBD

## Acceptance Criteria

- [ ] TBD

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
