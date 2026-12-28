# OpenMAIC Assessment & Hints (MAIC-06)

## 1. Scope / Trigger

Pure adapter/audit policy between OpenMAIC question/hint/feedback presentation and the existing LangGraph grading/hint authority. Apply when mapping question sources, building hint actions, auditing submissions/evidence/help levels, handling pending review, or enforcing that presentation events cannot unlock gates. Docs: `docs/openmaic-assessment.md`; implementation: `app/openmaic_assessment.py`; tests: `tests/test_openmaic_assessment.py`; fixtures: `tests/fixtures/openmaic_assessment/`.

## 2. Signatures

- `classify_question_source(snapshot, source_kind=None) -> "formal_practice|formal_review|example|temporary"`.
- `mastery_policy(source_kind)`, `evidence_policy(record)`.
- `next_hint_request(snapshot, *, action_id, expected_version) -> {action, before_level, level, label, help_level}`.
- `build_submission_audit(before, after, *, action_id, expected_version, source_kind=None, attempt_id=None, attempt_current=1, previously_answered=False, asked=False)`.
- `pending_review_record(audit, ...)`, `resolve_pending_review(record, *, verdict, detail=None, mastery=None, independent_evidence=False)`.
- `feedback_presentation(snapshot)`, `presentation_event_effect(event_type)`, `prompt_hint_level(prompt)`.

## 3. Contracts

- LangGraph/BFF `/turn` and `/state` remain sole writers of verdict/mastery/route/evidence; module only reads snapshots and returns audit/presentation data.
- Fixed hint levels: 1 重述, 2 回忆, 3 思路辅助线, 4 完整解法. `next_hint_request` allowed only for practice question with `hint` in prompt actions; after level 4 raises `AssessmentError("hint_limit_reached")`; other prompts raise `action_not_allowed`.
- Question source isolation: only `formal_practice` counts mastery/evidence; `formal_review` never counts mastery or independent evidence; `example`/`temporary` never count.
- Independent evidence only for formal practice, final LangGraph verdict (`correct|incorrect|partial`), first attempt, no hint/question/repeat help, `support=="independent"`, not previously answered, not pending. Help/retry requires new-question independent verification derived from audit fields; an external boolean cannot override or impersonate it.
- `attemptId` is correlation only; never present in `StudentAction`; idempotency stays `action_id + expected_version`.
- Gate covers practice/review question prompts and every non-final feedback state (`needs_judge`/`pending_review`/`error`/`not_graded`/missing final verdict). Only backend-allowed `retry`/`question` remain available; only `correct|incorrect|partial` are final verdicts. Service errors are not `incorrect`.
- `needs_judge`/`error`/`not_graded` -> pending_review record: preserved answer, `gate_locked=true`, `unlocks_gate=false`, `counts_as_wrong=false`, `mastery_eligible=false`; regrade is allowed only while `status=pending_review` and `resolved=false`, and resolution only from backend verdict/mastery.
- Presentation events (`cue_user`, `skip`, `discussion_confirm`, `end_qa`, `page_complete`, `bypass_question`, `feedback_followup`) never unlock gate or create evidence.

## 4. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Hint at level 4 or non-practice/non-question | Reject `hint_limit_reached` / `action_not_allowed` |
| Submit after hint/retry/question | Audit records hint level/help/support; `independent_evidence=false`; `requires_new_question_verification=true` |
| Example submit | `example_to_practice`, no mastery |
| Review/temporary source | `mastery_eligible=false` |
| Duplicate submit same action_id | Replay; no extra grader/answer/evidence |
| `needs_judge`/`error` | pending_review record preserving answer/gate; not marked wrong |
| Service error | Not an `incorrect` verdict; keep non-final gate/recovery route |
| `formal_review` | Never mastery or independent evidence |
| Regrade when not pending or already resolved | Reject; no local verdict/mastery change |
| Resolve without verdict | ValueError; no local mastery guess |
| Feedback follow-up question | Same verdict/mastery/question_id; adds followup timeline only |

## 5. Good / Base / Bad Cases

- Good: four hints with fixed labels, submit after hint yields audited help/hint but not independent; example self-check yields no mastery; independent practice submit yields evidence_n 1; needs_judge creates pending review then regrade resolves via backend.
- Base: duplicate submit replay returns same state without new answer row.
- Bad: unlocking gate on cue_user/skip, marking example/hint as independent mastery, using attemptId as idempotency key, or resolving pending review locally.

## 6. Tests Required

- Run `tests.test_openmaic_assessment` (fixtures/policy, four-level hints on real API, audit/help/independent flags, example isolation, duplicate replay, pending_review + regrade).
- Run full backend suite.
- Real OpenMAIC assessment page rendering and desktop/mobile checks are not executed here; do not report as passed.

## 7. Wrong vs Correct

### Wrong

Treat example or hint-assisted submission as independent first evidence, let skip/cue_user unlock required gate, or put `attemptId` into the `/turn` action as an idempotency replacement.

### Correct

Keep grading authority in backend, record source/hint/support/attempt in audit, send only `{type:"submit", action_id, expected_version, input}` to `/turn`, and route uncertain grading to pending_review preserving the answer and gate until backend resolution.
