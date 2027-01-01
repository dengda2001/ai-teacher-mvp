# MAIC-15C-6B 执行计划

1. [ ] Inventory the 15A–15C-6 input/output contracts and add a dependency/index manifest with file-level producers and consumers.
2. [ ] Define and implement the generic legal-KP request/response schema and provenance propagation; reject missing/invalid source selectors without course-specific branches.
3. [ ] Connect AI teacher-script generation to the source fingerprint and add a copy guard proving narration is not the raw source text; preserve citations and fallback.
4. [ ] Connect the resulting script to the existing 15C-3 visual-plan generator and 15C-4/5/6 revision/timeline validators, including subtitle de-duplication and theme propagation.
5. [ ] Add immutable review-cache records, checksum validation, explicit teacher approval gate, rejected/pending fallback, and isolated classroom export.
6. [ ] Add unit/contract tests for generic KP, cache invalidation, source/image failure, no-copy narration, approval gate, `speech_index`, dark theme, and unchanged native/LangGraph boundaries.
7. [ ] Run the two known real-source samples (`physics_heat`, `maths_circles`) as API regression only; do not select new blind-test samples.

## Validation and review gates

- `.venv/bin/python -m unittest -v tests.test_openmaic_auto_author` (plus new focused tests).
- `.venv/bin/python -m scripts.openmaic_auto_author --source data/source/new-book/ch23_heating_effect_of_an_electric_current.html --target heat --out /private/tmp/maic6b-heat`.
- `.venv/bin/python -m scripts.openmaic_auto_author --source 'data/source/new-book/Maths/3. length_area_volume.html' --target circles --out /private/tmp/maic6b-circles`.
- Existing OpenMAIC suite and frontend type/build checks where touched.
- Inspect generated manifests/logs for source/script/visual/review fingerprints and ensure no writes to `data/ch23_legacy.sqlite` or `.idea/`.

Rollback: remove only isolated `/private/tmp/maic6b-*` outputs and the new pending cache; never delete or overwrite an approved revision, original source, database, or existing preview.
