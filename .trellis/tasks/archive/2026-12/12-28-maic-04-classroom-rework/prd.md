# MAIC-04课堂边界返修验收

## Source

本任务返修并验收已归档任务 `.trellis/tasks/archive/2026-12/12-28-maic-04-classroom/prd.md`（原生课堂入口与播放）。原 PRD 的课堂交互边界、LangGraph 教学决策独占权、正式 submit 与断点恢复要求继续有效；本任务只补强下列四个边界缺口。

## Goal

在不扩大 MAIC-04 原范围的前提下，锁定课堂入口/桥接事件的安全边界，并为实现方提供可独立验证的返修验收口径。

## Scope

- 禁止旁路：旁路追问、可选启发、题前求助和必答理解检查不得绕过既有后端 gate、正式判题、进度或学习证据链；旁路事件不得投递 `/turn question` 或触发 `followup_agent`。
- 旧题标识拒绝：携带过期题目/阶段/`gate_id` 的 submit、hint、理解检查或恢复动作必须被后端拒绝，不能推进当前断点或写入当前题证据。
- 异常事件去重原子性：同一事件在重试、并发和断线重放下至多产生一次状态变更与一次学习证据；去重键检查与写入必须原子完成，失败不得留下半完成状态。
- 恢复隔离：刷新/断线恢复只能恢复当前会话与当前断点的状态；旧课堂、旧题、旧阶段或其他会话的事件不得污染当前状态，恢复失败应安全停留并可重试。

## Explicit non-goals

不重写 OpenMAIC 界面，不恢复旧阅读定时器，不新增教学路径或判题规则，不把课堂播放状态等同于教学进度，不修改原 MAIC-04 之外的 authoring、remediation、rollout 范围。

## Acceptance criteria

- [ ] 对四类旁路入口分别有拒绝/受控回退证据，并证明不会触发 `/turn question`、`followup_agent`、进度推进或重复证据。
- [ ] 旧 `question_id`、`stage_id`、`gate_id` 组合在 submit、hint、理解检查和恢复路径均被拒绝；当前断点保持不变。
- [ ] 并发、重试、断线重放的同一异常事件通过原子去重至多写一次状态/证据；至少有失败回滚或幂等重试证据。
- [ ] 不同会话、不同课堂、不同题目/阶段的恢复数据相互隔离；过期恢复不会自动前进，刷新后可安全重试。
- [ ] 原 MAIC-04 PRD 的其他验收项继续成立；本任务不引入旁路或旧入口回归。

## Goal

针对已归档 MAIC-04 原生课堂入口与播放 PRD 的边界返修验收：禁止旁路、旧题标识拒绝、异常事件去重原子性、恢复隔离。

## Requirements

- TBD

## Acceptance Criteria

- [ ] TBD

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
