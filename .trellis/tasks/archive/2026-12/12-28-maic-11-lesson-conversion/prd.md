# MAIC-11 原始教案动画互动转换

## Goal

将原始教案按原顺序、原意、原图优先转换为 OpenMAIC 动画互动课堂；优先复用原互动，必要时基于原图重绘，AI 仅生成讲稿/高亮/激光动画，OpenMAIC 执行呈现。依赖 MAIC-10。

## Requirements

- Depends on MAIC-10 approved content and runs in parallel with MAIC-12; release requires both to pass.
- Preserve original order, intent, and image priority; reuse existing OpenMAIC interactions and require review for any redraw.
- AI may generate bounded narration, highlight, and laser-animation suggestions only; OpenMAIC executes the reviewed scene plan.
- Do not transform unreviewed/preview-only sources. A missing anchor, semantic drift, or asset mismatch blocks and rolls back to the prior approved classroom revision.
- Evidence includes source-to-scene mapping, redraw review, and OpenMAIC execution checks for representative courses.

## Acceptance Criteria

- [ ] Every scene retains source anchors, order, asset, interaction, and revision IDs.
- [ ] Original image/meaning preservation and any redraw are reviewable.
- [ ] AI output cannot replace source facts and OpenMAIC validation passes.
- [ ] Failure preserves the previous approved classroom revision; release waits for MAIC-12.

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
