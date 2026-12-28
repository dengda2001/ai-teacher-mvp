# MAIC-10 New Book全量解析与增量同步

## Goal

以 New Book 权威 HTML 库为输入，完成 49 份教材全量解析、完整性检查、KP/图/公式/实验/例题/练习/解答来源审计与安全增量同步；19 份当前基线标记为 did-not-check，默认仅预览不自动发布。

## Requirements

- New Book is the authoritative HTML library: parse all 49 files and retain path/anchor/source hash for every extracted item.
- The 19 current `did-not-check` files are baseline-preview only and must not auto-publish.
- Every report lists source counts, omissions, and diffs for KP, images, formulas, experiments, examples, practice, and solutions.
- Incremental sync uses source/parser fingerprints and creates a new revision for changes; approved and published revisions are immutable.
- Missing sources, duplicate IDs, broken references, or count/order drift block release and preserve the last approved revision.

Dependency/evidence: MAIC-03 source contract; run the MAIC-10 parser and completeness checks, and retain a redacted manifest, cache report, and publish-protection evidence for MAIC-11/12.

## Acceptance Criteria

- [ ] 49-file manifest and 19-file preview-only baseline are explicit.
- [ ] Required content counts, source anchors, omissions, and diffs are reproducible.
- [ ] Incremental cache hits unchanged files, creates a new revision for changed files, and cannot mutate published content.
- [ ] A failing completeness check blocks publish and leaves the prior approved revision usable.

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
