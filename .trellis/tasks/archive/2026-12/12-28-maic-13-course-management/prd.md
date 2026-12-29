# MAIC-13 教师课程与学生进度管理

## Goal

按科目/教材课程/章节/单 KP/跨章组合管理课程并分配给不同学生；学生课程、课堂状态和进度严格隔离。依赖 MAIC-09 与 MAIC-10～12。

## Requirements

- Depends on MAIC-09 evidence and released MAIC-10/11/12 content; preview or unreviewed revisions are ineligible.
- Teachers can compose assignments by subject, textbook course, chapter, one KP, or cross-chapter combination, then assign/revoke per student.
- Progress is isolated by student, course revision, chapter, and KP; cross-chapter views aggregate only authorized records.
- Every assignment/progress mutation is authorized and auditable. Failed or stale-revision operations preserve prior state.
- Evidence covers assignment/revocation, isolation, stale revisions, and rollback.

## Acceptance Criteria

- [ ] All requested selection scopes and per-student assignment/revocation work.
- [ ] Student/course/revision/chapter/KP progress cannot cross tenant or student boundaries.
- [ ] Unauthorized and stale-revision actions fail without mutation and leave audit evidence.
- [ ] MAIC-09 plus MAIC-10/11/12 release evidence is present before activation.

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
