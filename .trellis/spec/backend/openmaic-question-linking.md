# OpenMAIC Question Linking (MAIC-12)

## 1. Scope / Trigger

Apply when importing approved New Book questions, preserving source spans, associating KP/chapter links, reviewing candidates, publishing teacher revisions, or bridging a released question into formal submission. Implementation: `app/openmaic_questions.py`; tests: `tests/test_openmaic_questions.py`; acceptance contract: `docs/openmaic-question-linking.md`.

## 2. Signatures

```python
Questions(book, teacher_id)
Questions.draft(paths, *, actor, targets=None) -> draft
Questions.publish(draft, *, actor, resolutions=None) -> revision
Questions.rollback(revision, *, actor) -> revision
Questions.formal_submit(revision, path, payload, snapshot, binding, *, action_id) -> action
```

## 3. Contracts

- `draft` carries source revisions, question/answer/explanation spans and SHA-256 values, links, `document`, `fields`, `omitted_controls`, and a review ID list.
- `publish` requires the same re-drafted payload, teacher resolutions for every non-exact item, approved lesson revisions, and links limited to selected targets.
- `formal_submit` returns only the existing `/turn` `submit` action with `expected_version`, `input`, and the supplied idempotency action ID. LangGraph remains authoritative for verdict, mastery, retry, and gate state.
- MAIC-13 must assignment-scope the released revision before calling `formal_submit`; student projections never mutate the shared teacher release.

## 4. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Non-teacher actor | `PermissionError("teacher_required")` |
| Source/question/lesson drift | Reject (`source_drift`, `question_drift`, or `lesson_drift`); retain live revision |
| fuzzy/conflict/unlinked association or optional control | Add to review; require explicit teacher resolution |
| Unsupported non-optional button/select/media/input | Reject with `unsupported_question_control` |
| Missing/invalid resolution or link | Reject (`review_required` or `invalid_link`) |
| Stale live revision or assignment prompt | Reject (`stale_revision`, `unreleased_question`, or bridge version error) |
| External verdict/mastery/unlock request | Ignore as authority; map only to LangGraph `/turn` submit |

## 5. Good / Base / Bad Cases

- Good: teacher approves immutable source and lesson revisions, resolves workbook-to-KP fuzzy links, publishes, and MAIC-13 submits the current assignment-bound question through `/turn`.
- Base: exact links publish without resolutions; optional audited 3D controls remain visible in `omitted_controls` and still require review.
- Bad: replace answer HTML with AI output, silently drop an unsupported control, or accept client `mastery=True` to unlock a gate.

## 6. Tests Required

- `.venv/bin/python -m unittest -v tests.test_openmaic_questions`
- `.venv/bin/python -m unittest discover -v -s tests -p 'test_openmaic*.py'`
- Assert source span hashes, exact/fuzzy/conflict/unlinked review, teacher/student isolation, explicit rollback, formal submit mapping, workbook teacher decisions, optional controls, and real physics/maths pilot publication.

## 7. Wrong vs Correct

### Wrong

```python
if payload.get("verdict") == "correct":
    unlock_gate()
```

### Correct

```python
action = questions.formal_submit(
    live_revision, path, assignment_payload, authoritative_snapshot,
    assignment_binding, action_id=action_id,
)
# Send action to the existing LangGraph /turn endpoint.
```
