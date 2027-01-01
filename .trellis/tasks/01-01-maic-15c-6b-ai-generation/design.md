# MAIC-15C-6B 技术设计

## Boundary

本任务新增一个通用、课程无关的编排边界，连接既有 New Book ingestion、teacher-script、visual-plan、SVG/source/sync、review cache 和 isolated runtime。它只负责输入规范化、版本/指纹传递、上下游索引、缓存与发布闸门，不拥有题目判题或学生掌握状态。

## Data flow

```text
New Book HTML + KP selector + image anchor
        ↓ source snapshot/fingerprint (15C-5)
legal-KP input manifest
        ↓ AI teacher-script generation (not source copy)
script revision + citations + provenance
        ↓ 15C-3 visual plan candidate
validated visual revision (15C-4 SVG / 15C-5 image evidence)
        ↓ 15C-6 speech_index/timeline sync
review cache (immutable revision, pending/approved/rejected)
        ↓ explicit teacher approval only
isolated OpenMAIC classroom export
```

## Contracts

- `source`: path, page/anchor selector, source SHA-256, image asset SHA-256 (when present), parser version, `preview_only`/degraded reason.
- `script`: KP, language, model/provider/version, prompt version, generated teacher text, source citations, script fingerprint, `copy_guard` report. A source quote may be cited but cannot become the complete narration.
- `visual`: `openmaic-visual-plan/1`, script/source fingerprints, template/renderer versions, ordered actions and `speech_index`; 15C-4/5/6 validate and render this exact revision.
- `review`: revision fingerprint, all component fingerprints, checksum, reviewer identity/time/decision. Only `approved` is exportable; rejected/pending keeps the last approved/original path.
- `classroom`: isolated directory, immutable revision manifest, sync/runtime logs, and no formal answer/progress ownership.

## Caching and rollback

Use content-addressed local cache keys over source + generated script + visual spec + language + model/prompt/parser/template/renderer versions. Read paths verify checksum and schema before reuse. Any mismatch creates a new pending revision. Approval moves only a teacher-side pointer; the previous approved revision and original source remain recoverable. Failed generation or rendering must not mutate the live pointer.

## Subtitle and theme behavior

The canonical narration is one `speech_index` stream. The classroom may show a single synchronized subtitle/bubble presentation; if both host and iframe surfaces are enabled, one is marked presentation-only and must not trigger a second speech event. Theme (`light`/`dark`) is a host-to-visual render parameter included in the revision/render evidence, with a light-safe fallback. A missing theme bridge is reported and never changes source or teaching state.

## Compatibility and safety

The orchestrator consumes existing contracts rather than adding course-name branches. Native single-choice/experiment events and LangGraph waits remain untouched. No generated plan can become publishable without explicit review. 15C-7 receives cold-run artifacts only after this chain is complete; no blind samples are selected here.
