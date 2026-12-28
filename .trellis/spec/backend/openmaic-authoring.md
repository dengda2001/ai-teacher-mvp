# OpenMAIC Authoring, Review & Publication (MAIC-08)

## 1. Scope / Trigger

Durable teacher-side batch generation and publication pipeline for OpenMAIC scene plans. Apply when expanding book/chapter/KP/segment jobs, claiming leases, accounting cost, reviewing candidates, regenerating selected segments, publishing or rolling back revisions. Contract: `docs/openmaic-authoring.md`; implementation: `app/openmaic_authoring.py`; tests: `tests/test_openmaic_authoring.py`, `tests/test_openmaic_scenes.py`.

## 2. Contracts

- A submit expands MAIC-03 KPInput into chapter/KP/segment jobs. Revision fingerprint and job primary keys make repeated submit idempotent; duplicate submission returns the existing revision.
- Revision lifecycle is `draft -> review -> approved -> published`; old versions remain auditable and may be `rolled_back`. Jobs use queued/running/retryable/failed/cancelled/done with lease expiry and bounded retry/backoff.
- Authoring slot is explicit server configuration (`MAIC_AUTHORING_API_KEY`, `BASE_URL`, `MODEL`, input/output rates). Missing/invalid configuration stops; never guess provider/model or expose secrets.
- Reserve and settle integer micro-CNY costs. Missing usage, model changes, reservation overflow, budget overflow, or attempt exhaustion are blockers. Events record stable metadata, not keys or sensitive full prompts.
- Preview revalidates scene schema, source/relation/prediction evidence, segment coverage/order, idempotency key, cost ledger, and contract. Any blocker prevents approval/publication.
- Local regeneration creates a child revision and inherits completed non-selected segments. It must not mutate already reviewed segments. Publication atomically switches `live(book)` only to a blocker-free approved revision; rollback restores the previous safe approved pointer.

## 3. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Missing slot/provider/model/rates | Stop with explicit configuration error; no guessed provider |
| Duplicate submit | Return existing revision; no duplicate budget/jobs |
| Active lease/heartbeat | Keep running; expired lease may be reclaimed |
| Provider retryable failure | Retry with bounded exponential backoff; then failed |
| Missing usage/model changed/reservation or budget exceeded | Fail job and block review/publication |
| Incomplete/invalid/source-mismatched segment | Preview blocker; cannot approve/publish |
| Local regeneration | New revision; inherit unchanged completed segments |
| Publish unapproved/blocker revision | Reject; live pointer unchanged |
| Rollback without safe previous approved revision | Reject; retain current publication |

## 4. Tests Required

- Run `.venv/bin/python -m unittest -v tests.test_openmaic_authoring tests.test_openmaic_scenes`.
- Run `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -p 'test_openmaic*.py'`.
- Real provider/API-key, LLM quality, browser teacher UI, and production multi-worker checks are not executed here; do not report them as passed.
