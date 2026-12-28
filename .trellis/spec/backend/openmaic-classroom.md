# OpenMAIC Classroom Gateway (MAIC-04)

## 1. Scope / Trigger

Bridge gateway between authoritative Python teaching snapshots and OpenMAIC classroom events/commands. Apply when routing classroom playback/interaction/chat/voice/whiteboard/replay/page-switch/gate events, emitting classroom commands, or implementing refresh/disconnect recovery. Full contract and capability matrix: `docs/openmaic-classroom.md`; implementation: `app/openmaic_bridge.py`, `app/openmaic_classroom.py`; tests: `tests/test_openmaic_classroom.py`, `tests/test_openmaic_bridge_contract.py`.

## 2. Signatures

- `validate_bridge_message(message, ctx) -> {decision, code, retryable, duplicate}` — shared envelope/identity/version/gate/idempotency/order validator.
- `ClassroomController(binding, plans, *, snapshot=None, state=None)`:
  - `apply_snapshot(snapshot)`, `build_sync_command`, `build_play_segment_command`, `build_restore_breakpoint_command`, `build_set_gate_command`;
  - `make_event(...)`, `handle_event(message, snapshot=None) -> outcome`;
  - `reconcile(snapshot, pending_action=None)`, `export_state()`;
  - `derive_gate(snapshot)`, `map_formal_submit(payload, snapshot, binding, action_id=None)`.
- Tests: `.venv/bin/python -m unittest -v tests.test_openmaic_classroom tests.test_openmaic_bridge_contract`.

## 3. Contracts

- Teaching authority remains `/api/lessons`, `/turn`, `/state`; classroom state stores only `browse_position`, `breakpoints`, `dialogue`, `whiteboard`, `voice`, `interaction`, `widget_state`, `audit`, `errors`, `gate`, sequence/idempotency cursor — never `prompt`/`timeline`/`answer`/`mastery`/`verdict`.
- Gate is derived from backend snapshot: locked only when `prompt.kind=="question"` and `stage in ("practice","review")`; `gate_id="gate:{prompt_id}"`; classroom commands/events cannot unlock locally. Only backend snapshot changes after `/turn` update gate.
- `classroom.sync_snapshot.payload.attemptId` comes from the real prompt: `prompt.attempt_id`, then `prompt.attemptId`, otherwise `attempt:{prompt_id}`. Gate identity is derived from `gate_id`; never synthesize or retain a stale attempt locally.
- `page.switch_requested` allowed only for declared same-plan scene with matching `scene_version` and no locked gate; otherwise `bridge_version_mismatch`/`bridge_gate_required`. `replay.requested` changes browse position only and keeps gate locked.
- `question.bypass_asked` requires `forward_to_turn=false`; gateway records dialogue and returns `call_turn=false`, `student_action=null` — never `/turn question`/`followup_agent`.
- `question.help_requested` routes to `backend_hint` if `hint` in prompt actions else `backend_question` if `question` allowed; never directly answers; otherwise `action_not_allowed`.
- `gate.submitted` requires matching current `gate_id` and backend `submit` permission; routes to backend only, and a locked gate rejects bypass questions/discussion/cue handoffs. `formal.answer_submitted` requires `prompt_id`, validates the real current prompt's `question_id`, `kp_id`, `attemptId`, same-lesson binding, stage and submit permission, then maps via `map_formal_submit` to existing `StudentAction.submit` with `action_id+expected_version`; correlation fields do not replace idempotency.
- `voice.audio_ended` triggers continue at most once per `request_id`, but only after the same instance has accepted a valid `voice.position` matching request/segment/turn and current scene, with no locked gate, no in-progress turn, and `continue` permission. Refresh requires a new position; snapshot/replay/page/breakpoint changes invalidate playback qualification. `classroom.error` falls back to `native_openmaic_entry`; unavailable runtime returns `bridge_runtime_unavailable` retryable.
- `reconcile`: `read_only` / `wait` (`in_progress_turn_id`, poll 1000ms) / `start` (reuse pending start `action_id`) / `retry_same_action` (reuse pending `action_id`) / `ready` with optional restored breakpoint command. Stale breakpoint version returns no restore command.
- No `ReadingPace`, timers, threads, or async loops drive teaching progress.
- `ClassroomController` uses an instance-scoped `RLock` for event handling; concurrent replays dedupe to one effect. Exported `restore_key` binds tenant/student/lesson/plan/course, snapshot version, prompt/question/stage/attempt/kp, and scene versions; mismatches import no classroom state or breakpoint.

## 4. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Bypass question with `forward_to_turn != false` | Reject `bridge_gate_required`; no dialogue write |
| Widget action not in four allowed | Reject `action_not_allowed`; no seq/state consumption |
| Stale/duplicate/out-of-order/cross-identity event | Reject via validator (`bridge_stale_sequence`/`bridge_out_of_order`/`bridge_identity_mismatch`) without side effects |
| Page switch unknown scene/version or while gate locked | Reject `bridge_version_mismatch` / `bridge_gate_required` |
| Stale or missing `gate_id` | Reject `bridge_gate_required`; gate stays locked |
| Formal submit missing/stale `prompt_id`, `question_id`, `kp_id`, `attemptId`, lesson or submit permission | Reject before routing to `/turn`; no teaching write |
| Help request without hint/question action | Reject `action_not_allowed` |
| Locked gate bypass question/discussion/cue handoff | Reject `bridge_gate_required`; no bypass side effect |
| Invalid playback `action_index` | Reject before event dedupe/sequence consumption; retry remains possible |
| Formal submit lesson/stage mismatch | Reject `bridge_binding_missing` / `action_not_allowed` |
| Runtime unavailable / classroom.error | Retryable reject or `native_openmaic_entry` fallback; no teaching write |

## 5. Good / Base / Bad Cases

- Good: start via real `/turn`; classroom events update only classroom state; gate locks at practice prompt; hint changes prompt/gate id; valid gate submit and mapped formal submit go through backend; replay same action does not re-grade; restore JSON state + `/state` reconcile recovers breakpoints.
- Base: classroom error keeps native entry; malformed/stale events rejected without consuming sequence.
- Bad: letting page switch or discussion skip bypass a locked gate, sending bypass chat to `/turn question`, or unlocking gate locally from `gate.submitted`.

## 6. Tests Required

- Run `tests.test_openmaic_classroom` (real FastAPI Temp SQLite flow: commands/events, gate_required, bypass/help routing, formal submit judge once/replay, breakpoint recovery, state separation, no timer symbols).
- Run `tests.test_openmaic_bridge_contract` and full backend suite.
- Real OpenMAIC browser page integration and desktop/mobile/touch checks are not executed here; do not report them as passed.
- Current MAIC-04 rework evidence: targeted `test_openmaic*.py` discover passes 27 tests, including concurrent instance-lock dedupe, recovery binding isolation, and corrupt-breakpoint rejection; browser/page checks remain unverified.

## 7. Wrong vs Correct

### Wrong

Treat classroom playback/chat/quiz events as teaching progress, unlock a gate after `gate.submitted`, or let a page switch/browse action bypass a locked required prompt.

### Correct

Keep Python `/state` authoritative, derive gates from the snapshot, route bypass chat only to dialogue records, send formal answers through `action_id+expected_version` `/turn`, and restore classroom browse/breakpoint state separately after reconciliation.
