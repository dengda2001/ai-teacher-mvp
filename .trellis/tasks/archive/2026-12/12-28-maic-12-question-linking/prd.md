# MAIC-12 原题答案解析与知识点关联校验

## Goal

保留原题、原答案、原解析，不由 AI 替换；自动关联知识点并校验来源，模糊关联进入教师复核，正式判题继续由 LangGraph 负责，教师与学生数据隔离。依赖 MAIC-10。

## Requirements

- Depends on MAIC-10 approved content and runs in parallel with MAIC-11; release requires both to pass.
- Original question, answer, and explanation are immutable and cannot be replaced by AI.
- Link single/multiple KP, chapter, and cross-chapter candidates; fuzzy, conflicting, or unlinked results require teacher review and cannot auto-publish.
- Keep teacher/student projections isolated. Formal submit, verdict, mastery, retry, and gate remain LangGraph-owned.
- Evidence covers exact/fuzzy/conflict cases, source hashes, isolation, and formal LangGraph routing; failure rolls back the prior approved question revision.

## Acceptance Criteria

- [ ] Source question/answer/explanation hashes are unchanged.
- [ ] Automatic links and review queues cover exact, fuzzy, conflicting, and missing cases.
- [ ] Unauthorized teacher/student access is rejected and formal grading is LangGraph-routed.
- [ ] Release is blocked unless MAIC-11 also passes.

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
