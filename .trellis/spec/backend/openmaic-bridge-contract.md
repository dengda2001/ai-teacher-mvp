# OpenMAIC Bridge Contract

## 1. Scope / Trigger

Game-planning contract for integrating the OpenMAIC classroom (fixed snapshot `de331b9`, Runtime contract `0.35.0`) with the Python teaching service. Apply when adding bridge commands/events, lesson-to-scene bindings, classroom adapters, or recovery logic. Full specification and fixtures live in `docs/openmaic-bridge-contract.md` and `docs/openmaic-bridge-contract/fixtures/`.

## 2. Signatures

- Authoritative teaching API (unchanged): `POST /api/lessons`, `POST /api/lessons/{lesson_id}/turn` (SSE), `GET /api/lessons/{lesson_id}/state`.
- Bridge envelope: `schema_version="openmaic-bridge/1"`, `message_kind` (`command|event|receipt`), `message_id`, `type`, `source/target`, `actor{tenant_id,student_id,role}`, `correlation_id`, `occurred_at_ms`, `binding`, `payload`; events add monotonic `classroom_seq`.
- Binding chain: `lesson_id → plan_version_id → (kp_id, segment_id) → (course_id, course_version, scene_id, scene_version) → action_index`.
- Contract tests: `.venv/bin/python -m unittest -v tests.test_openmaic_bridge_contract`.

## 3. Contracts

- Python `/api/lessons`, `/turn`, `/state` remain the only teaching authority; OpenMAIC executes classroom playback/interaction and reports events. Playback progress, breakpoints, browse position and teaching progress are stored separately.
- Student actions keep `action_id` (idempotency, looked up before `expected_version`) and `expected_version` (snapshot optimistic lock); allowed actions come only from `snapshot.prompt.actions[]` (plus the `start` initial-state exception).
- Every bridge command/event must carry tenant/student/lesson identity and all version fields. `legacy_limited` plans are not bridgeable.
- Classroom bypass questions (`question.bypass_asked`) record only; they never call `/turn question`, trigger `followup_agent`, or change progress. Pre-question help and required gates go through backend-controlled `hint`/`question`/formal `submit` with `gate_id` where defined.
- Formal submit maps to existing `StudentAction.submit`; `attemptId/questionVersionId/lessonId/kpId/practice_kind` are correlation fields only and do not replace `action_id + expected_version`.
- `copyCourse` (`501 NOT_IMPLEMENTED`), speech (`400 MISSING_PROVIDER`), and unverified Runtime APIs are not hard dependencies.

## 4. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Duplicate `command_id` with identical content | Return original receipt with `duplicate:true`; no second side effect |
| Duplicate `command_id` with different content | Reject `bridge_command_conflict`; keep original receipt |
| Cross tenant/student/lesson identity | Reject `bridge_identity_mismatch` (lesson owner mismatch may surface as 404 `lesson_not_found`); no state write |
| `classroom_seq <= last_applied` or duplicate `message_id` | Ignore/dedupe (`bridge_stale_sequence`), no side effect |
| `classroom_seq` gap | Reject `bridge_out_of_order` (retryable after reconcile/replay) |
| Plan/course/scene version mismatch or `legacy_limited` | Reject `bridge_version_mismatch`; revoke/switch binding only via server |
| Missing binding/correlation/identity fields | Reject `bridge_binding_missing` |
| Unlock/submit required gate without backend `gate_id`/permission; bypass question forwarded to `/turn` | Reject `bridge_gate_required`; gate stays locked |
| Action not in `prompt.actions` | Backend returns `400 action_not_allowed`; state unchanged |
| Stale `expected_version` with new `action_id` | Backend returns `409 version_conflict` + current `snapshot` |
| Same `action_id` retry after success (even old version) | 200 SSE replay: single `turn_completed{replayed:true}`; version unchanged; no re-grade/duplicate answer |
| Runtime unavailable | `bridge_runtime_unavailable` retryable; keep native entry and record correlation |

## 5. Good / Base / Bad Cases

- Good: `start → continue → skip → hint → submit` chain passes gate/version checks, final `GET /state` equals `turn_completed.snapshot`, duplicate submit replay does not call grader or add `answer` rows.
- Base: classroom playback/breakpoint/browse events are stored separately and do not change `Snapshot.version` or mastery.
- Bad: treating OpenMAIC chat/quiz/playback completion as verdict/evidence, reusing a stale scene version, forwarding a bypass question to `/turn question`, or letting a discussion skip unlock a required gate.

## 6. Tests Required

- Run `tests.test_openmaic_bridge_contract`: fixture envelope validation (5 command types, 13 event types), 21-case rejection matrix, formal submit mapping, full API chain, replay no-duplicate-grader/answer assertions, cross-identity/401/403 checks.
- Run full backend suite `.venv/bin/python -m unittest discover -s tests`.
- Page-level desktop/mobile/touch evidence remains owned by later MAIC tasks; fixtures do not replace product acceptance.

## 7. Wrong vs Correct

### Wrong

Use a client-invented scene/action without version binding, or create a new `action_id` after a timeout/reconnect.

### Correct

Resolve the binding server-side, carry all version fields, reuse the original `action_id`/`expected_version` on retry, reconcile with `GET /state`, and reject stale/cross-identity events without side effects.
