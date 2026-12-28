# 补救与回看

## Goal

规划基于正式判题的补救、回看与状态恢复。

## Requirements

- 依赖 MAIC-06；按教材版本/KP/错因/策略/生成版本匹配并复用共享补救教案。
- 未命中时课堂先白板答疑，后台异步生成；可回主线、回看已学内容和恢复复习计划，已理解点不插播。
- 学生答案、对话、进度和补救轮次隔离；迟到结果不得串入他人或已结束课次。

## Acceptance Criteria

- [ ] 命中、未命中、生成失败、回主线、回看和退出续学均可复现，正式证据不被回看污染。
- [ ] 异步补救按学生/版本/目标隔离，重试幂等；已理解知识点不插播。
- [ ] 补救沿用复习进度、时间预算、策略和判题，失败回退原课堂与白板路径。

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
