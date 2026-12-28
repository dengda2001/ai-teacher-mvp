# OpenMAIC Remediation & Replay (MAIC-07)

## 1. Scope / Trigger

Server-managed remediation overlay for a classroom after a backend formal verdict. Apply when matching a shared remediation lesson, queuing generation, resuming a lesson, returning to mainline, replaying learned scenes, or restoring review budget. Contract: `docs/openmaic-remediation.md`; implementation: `app/openmaic_remediation.py`; tests: `tests/test_openmaic_remediation.py`.

## 2. Contracts

- LangGraph/BFF remains the sole authority for verdict, mastery, progress, review budget, and evidence. This module reads the owner snapshot/checkpoint and never grades, creates questions, or writes formal evidence.
- Shared lesson key is `(textbook, kp, confirmed cause, strategy, generation)` and contains only closed-vocabulary generic steps. Student answers, feedback, diagnosis text, lesson IDs, and private data never enter the shared plan.
- Runtime binding includes tenant/student/lesson/plan/course identity. A remediation attempt is scoped to that binding plus snapshot version; reconnect, worker completion, and replay revalidate the live context.
- Eligibility requires active lesson, no in-progress turn, positive remaining budget, unpassed target KP, practice/review feedback, and backend verdict `incorrect|partial`; correct, pending/error, passed, stale, or expired contexts stay on mainline.
- Cache/job idempotency is enforced by SQLite uniqueness on scope/version and scope/attempt. Worker completion is conditional on the current token, running status, and unexpired deadline.
- Cache hits route to immutable lesson steps. Cache misses route first to a whiteboard instruction and queue one generation job. Failure/timeout/late completion preserves the mainline/whiteboard fallback and cannot mutate a different or ended classroom.
- `return_mainline` closes the attempt and clears browse state. Replay changes classroom browse position only, requires a learned target scene, and never writes independent mastery evidence.

## 3. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Wrong tenant/student/course/version or changed KP/prompt | Reject or mainline; no current route mutation |
| Correct/pending/error verdict, passed KP, ended/expired lesson | Mainline; no remediation insertion |
| Shared plan hit | `lesson` route with immutable plan version; no grading/evidence |
| No shared plan | `whiteboard` route, one idempotent async job |
| Generation failure/timeout/executor failure | Failed job; whiteboard/mainline fallback; retry may requeue once |
| Late worker after close/end/pass/new target/other student | No current-state mutation; shared candidate only if valid |
| Replay unknown or unlearned scene | Reject `scene_not_learned`; no browse/evidence write |
| Disconnect/reconnect | Re-read authoritative snapshot and preserve review remaining budget |

## 4. Tests Required

- Run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p 'test_openmaic*.py'`.
- Real OpenMAIC browser, desktop/mobile replay UI, external generation queue, and teacher page checks are not executed here; do not report them as passed.
