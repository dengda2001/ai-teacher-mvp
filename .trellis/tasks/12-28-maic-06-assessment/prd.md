# 正式判题与提示

## Goal

规划课内正式判题、提示和教学权威边界。

## Requirements

- 依赖 MAIC-04；所有呈现、作答、提示交互经 OpenMAIC，LangGraph 是唯一判定和路由来源。
- 正式审核题与临时题/例题隔离，临时题和例题不计掌握；固定四级提示：重述、回忆、思路辅助线、完整解法。
- 随时插话/可选启发由 OpenMAIC 原生回答呈现，不投正式 question、不双答；必答题前求助只能走后端 hint 或受控 question→student_turn→followup_agent。
- 提示后必须换题独立验证，必答门槛不可绕过；答案提交走 practice/review/例题节点，非 student_turn 判题；提交幂等，判不了进入待复核。

## Acceptance Criteria

- [ ] OpenMAIC 完整呈现输入、提示和反馈；LangGraph 唯一写入 verdict、mastery、route。
- [ ] 题目类别、提示级别、帮助程度和换题证据可审计。
- [ ] `cue_user/skip/结束QA/页面完成` 不解除必答；回同题保留草稿和提示级别；反馈后可讲错因但不产生新判题证据。
- [ ] `action_id + expected_version` 负责幂等；`attemptId` 仅业务关联。重复提交、刷新、断线、超时均不重复证据或扣费，无法判断可恢复复核。

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
