# OpenMAIC Scene Contract (MAIC-03)

## 1. Scope / Trigger

Pure scene planning/generation/validation from T43 fixed lesson-plan targets to OpenMAIC native `Scene`/`Action` structures (snapshot `de331b9`, `@openmaic/dsl` 0.14.1 rules). Apply when generating standard scenes, changing `KPInput`/`SegmentPlan` fields, or adding validation/fallback/idempotency. Full contract: `docs/openmaic-scene-contract.md`; implementation: `app/openmaic_scenes.py`; fixtures: `tests/fixtures/openmaic_scenes/`.

## 2. Signatures

- `build_kp_input_from_t43_plan(plan, structure, target, annotations) -> KPInput` (requires `source-plan-v1` and `status=="ok"`).
- `validate_kp_input(kp_input) -> list[diagnostic]`.
- `generate_scene_plans(kp_input, *, revision=1, previous=None) -> {ok, plans, rejected, fallbacks, idempotency_key, ...}`.
- `validate_scene_plan(plan) -> list[diagnostic]`.
- `validate_playback_sequence(plans)`, `resume_from_breakpoint(plan, action_index)`.
- Tests: `.venv/bin/python -m unittest -v tests.test_openmaic_scenes`.

## 3. Contracts

- `KPInput` requires source path/sha256, target, ordered segments matching the T43 target, each with `sourceRefs`, non-empty `relations[] {id,inputs[],output,rule,observable,check}`, `predictionPrompt {prompt,expected}`, `feedbackRule`, `sceneType` (`slide|interactive`), and `text`.
- Only interactive segments carry `variables[]` (valid min<max, step>0, default inside range), `constraints[]` (non-empty, unique ids), `targets[]`, `hiddenTargets[]`, self-contained `html`, and known `widgetType`.
- `SegmentPlan` pins `schema`, `rules_version`, `upstream_snapshot`, deterministic `idempotency_key` (`source.sha256:schema:target:segment_id:revision`), `revision`, `scene_version`, native `scene`, `evidence` (source/relations/prediction/action/feedback), and `playback_policy` (`effect_auto_clear_ms=5000`, `clear_on_scene_change=true`, `widget_state_buffer_ms=300`, `resume_at_action_boundary=true`).
- IDs are deterministic hashes from source/contract/target/segment/revision; never hard-code course Demo IDs.
- Slide scenes allow native slide actions only; spotlight/laser targets must exist in `canvas.elements[]`, each visual action must be followed by `speech`, and laser speech is short (<=120 chars).
- Interactive scenes allow only `speech` plus `widget_highlight|widget_setState|widget_annotation|widget_reveal`; widget targets must be declared and exist in `html`; hidden targets must be revealed before highlight/annotation; `widget_setState` keys must be declared variables within bounds.

## 4. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Missing source/relations/prediction/feedback/text | Reject segment with `SOURCE_MISSING` / `RELATION_INVALID` / `PREDICTION_INVALID` / `FEEDBACK_INVALID` / `SEGMENT_EMPTY`, localized by `segment_id` |
| Slide carries interactive data | Reject `UNEXPECTED_INTERACTIVE` |
| Invalid variable/constraint/widget config | Reject `VARIABLE_INVALID` / `CONSTRAINT_INVALID` / `INTERACTIVE_SPEC_INVALID` |
| Missing widget/slide target | Reject `WIDGET_TARGET_MISSING` / `SLIDE_TARGET_MISSING` |
| Widget action in slide, or unlisted interactive action | Reject `SLIDE_ACTION_NOT_ALLOWED` / `WIDGET_ACTION_NOT_ALLOWED` |
| Hidden target highlighted/annotated before reveal | Reject `WIDGET_REVEAL_ORDER` |
| Slide visual not followed by speech, or laser speech too long | Reject `SLIDE_ACTION_ORDER` / `SLIDE_LASER_TOO_LONG` |
| Wrong playback policy/version/schema | Reject `SCENE_DSL_INVALID` / `VERSION_MISMATCH` |
| Any segment failure with `previous` validated plan | Reject new plan, keep previous revision in `plans`, record `fallbacks`; never publish unvalidated scene |

## 5. Good / Base / Bad Cases

- Good: physics `heat` (2 segments) and maths `circles` (10 segments) generated from real T43 plans + annotations, all validated, no Demo IDs, same input/revision deterministic, new revision changes IDs/keys.
- Base: failed segment falls back to previous validated revision; without previous it is absent from `plans`.
- Bad: adding a slider to a plain slide, highlighting a hidden widget target before reveal, or publishing a plan whose target selector is missing from HTML.

## 6. Tests Required

- Run `tests.test_openmaic_scenes` (generation for both courses, fixture/T43 alignment, input validation localization, action/reveal/state/policy rejection, previous-revision fallback, deterministic IDs/idempotency, playback/resume checks).
- Run full backend suite `.venv/bin/python -m unittest discover -s tests`.
- Actual Runtime import/rendering, desktop/mobile/touch and export regression are not claimed by this task; MAIC-04/09 must execute them with evidence.

## 7. Wrong vs Correct

### Wrong

Call an LLM or invent Demo scene IDs at runtime; let a slide scene carry widget actions; republish a rejected scene without a previous validated fallback.

### Correct

Build `KPInput` from the fixed T43 plan with textbook source hashes, validate relations/targets/widgets, generate deterministic native DSL scenes, keep the `SegmentPlan` evidence and reject/fallback with segment-local diagnostics.
