# MAIC-06判题边界返修验收

## Source

本任务返修并验收已归档任务 `.trellis/tasks/archive/2026-12/12-28-maic-06-assessment/prd.md`（正式判题与提示）。原 PRD 的 LangGraph 判定权威、题目类别隔离、四级提示、提交幂等与待复核恢复继续有效；本任务只补强判题结果与课堂 gate 的安全边界。

## Goal

确保错误、待复核和 `formal_review` 结果不会被课堂误当作已完成或掌握，从而绕过必答 gate 或写入错误掌握度。

## Scope

- 结果分类与未决复核：服务/基础设施错误不是有效的 `incorrect`，不得冒充判错；只有 LangGraph 产生的 `correct`/`incorrect`/`partial` 才是最终判定并按后端路由。`needs_judge`、`pending_review`/未决复核结果不得解锁必答课堂 gate，只能沿后端规定的反馈、复核或重试路径继续。
- `formal_review` 隔离：`formal_review` 只能作为审核/待决状态，不计入 mastery、掌握度、正式正确证据或进度完成。
- 反馈锁：课堂收到 `needs_judge` 反馈时保持锁定；OpenMAIC 可以展示反馈/错因，但不得本地解锁、推进或伪造 verdict/mastery。
- 保持既有边界：正式 submit 仍经 LangGraph，`action_id + expected_version` 幂等，重复/刷新/断线不重复证据；旁路互动不进入正式判题。

## Explicit non-goals

不改变评分算法、提示内容、复核人工流程或 provider；不将 `formal_review` 转换为正确/错误；不执行真实外部判题服务验收，不修改 MAIC-04/05 范围。

## Acceptance criteria

- [ ] 服务错误不被转译为 `incorrect`；LangGraph 的 `incorrect` 按其既有反馈/补救路由处理。`needs_judge`、`pending_review`/未决复核保持课堂 gate 锁定，且拒绝 `cue_user`、skip、结束 QA 或页面完成作为解锁依据。
- [ ] `formal_review` 不新增 mastery、掌握度、正确证据、完成进度或正式 verdict；其反馈仅可呈现并进入复核状态。
- [ ] `needs_judge` 反馈可恢复复核/重试，但恢复前后课堂锁状态一致，且不会重复写证据或重复扣费。
- [ ] 旁路追问/可选启发不触发正式判题；合法正式 submit 仍受当前题、版本、gate 和幂等约束。
- [ ] 本次证据明确未执行真实外部判题服务验收；不把 mock/本地测试报告为外部服务通过。

## Goal

针对已归档 MAIC-06 正式判题与提示 PRD 的边界返修验收：错误或未决复核不得解锁，formal_review 不计掌握度，needs_judge 反馈保持课堂锁。

## Requirements

- TBD

## Acceptance Criteria

- [ ] TBD

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
