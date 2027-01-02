# MAIC-15C-6B 规划验证记录

2027-01-01

- Remote branch was pushed and verified before planning: `origin/docs/openmaic-integration-plan` = `a78952b57ef216592986adedc10b7d6b28bc0216`.
- Existing 15C-6 archive records successful dual-subject synchronization and explicitly leaves real TTS, theme propagation, double-caption choice, teacher review, and 15C-7 blind testing as boundaries.
- Existing 15C-7 artifacts confirm the required order: cold generation and random cross-subject blind sampling happen only after development and teacher review gates.
- Existing source code confirms New Book fingerprint/review primitives and visual-plan cache/checksum primitives; 6B should compose them rather than create course-specific branches.
- No product code, database, `.idea/`, or blind-test sample was changed during planning.

## Real-source rehearsal results

- Initial sandbox attempts were intentionally not treated as model evidence: `heat` returned `ConnectError`, and `circles` returned `excluded_kp`.
- After the source-reference and prompt/layout fixes, the final elevated rerun generated the physics `heat` candidate (`version=e74a0fd5…`, `schema=openmaic-visual-plan/1`, `cached=false`, `review_status=pending`, `publishable=false`, `peak_cny=0.162538`). The mathematics `circles` rerun remained safely blocked at visual validation with `fallback=retain_original`, `review_status=blocked`, `errors=[early_answer]`, `peak_cny=0.166868`.
- These are isolated rehearsal outcomes, not approval results. They confirm that a pending candidate is inspectable in isolation but cannot be imported as a formally published classroom; a visual/semantic failure keeps the original and blocks publication. No 15C-7 sample was selected.

## Final implementation and rehearsal status

- Pushed implementation commits: `76ec945` (generic authoring chain), `67c01e7` (safe layout repair), `a093021` (geometry validation/correction), and `7afb3fd` (visual-sync restore timing assertions). The planning commit is `569288b`.
- Current automated evidence: 159 OpenMAIC tests passed in the implementation batch; layout repair tests 13/13 passed; geometry/preview/author tests 11/11 passed. These are engineering checks, not teacher approval.
- Geometry rehearsal output `/private/tmp/maic6b-fixed/preview.json` records `original_sha256=1cc75e84da726b905ea557f7f72b447256cd9765e8e0ac453614d0ebbfa42445` and `corrected_sha256=01b2182a69440e9825a3ecef1b15e0d26f909cf8218b80448f2f41eeea484c6b`; corrected coordinates remain source-bound and publishable=false pending review.
- `/private/tmp/maic6b-fresh/browser.log` records the physics visual-sync six-step rehearsal and `Teaching rehearsal passed`. The mathematics `visualSyncBrowser` run expected 100 but timed out on `Circles, sectors and segments`; it is not marked passed.
- The physics narration phrase about heat generated over the same time condition requires human semantic review before any approval. No classroom entry was replaced, no pending candidate was published, and MAIC-15C-7 has not started.

## 2027-01-02 acceptance addendum

- Current implementation checkpoint is commit `352ec72`; the reported OpenMAIC verification batch is 168/168, and the frontend production build passed. The earlier B rehearsal first failed on the `fPerim` visibility assertion; that failure was not treated as a pass.
- The corrected C2 rehearsal ran once to terminal completion with exit code 0. Its retained log contains `Source prediction and explicit continuation OK C`, `maths_circles visual sync OK`, `Sector source and eight ordered reveals OK`, and `Maths classroom and revocation OK`. Screenshots include `prediction-C.png`, `feedback-C.png`, and the sector reveal captures. The checked student classroom frame had no evident caption, control-bar, or canvas overlap.
- The final isolated rehearsal also recorded physics and mathematics B visual-sync success and `Teaching rehearsal passed`; the last-page sequence was still running at the time of this note, so that tail is not represented as a completed independent acceptance.
- Source binding remains the structured `prediction.json` contract implemented in `app/openmaic_source_choice.py`; source choice, prediction, and feedback are rehearsal artifacts and remain review-gated.
- The synthetic geography and English materials were not exercised in a real classroom. These checks do not establish all-subject automatic question generation, teacher approval, or publication readiness. The English narration for the physics experiment remains an improvement item.
- The manual rehearsal service was switched only after confirming the mathematics plan contains `promptVersion=source-choice-v1` and the physics plan contains rehearsal revisions. Student dev-login then returned HTTP 200 for `/api/me`, `/api/chapters`, and `/api/my-courses`, with the two assigned courses visible and no revocation performed. This remains isolated rehearsal evidence, not production acceptance.
- Final `/private/tmp/jan2-final/browser.log` reached the terminal `Teacher assignment, student classroom mapping and revocation OK`. It also records physics visual sync (`expected: 2`, confirmed `[1, 3, 4, 5, 6]`), `Source prediction and explicit continuation OK B`, mathematics visual sync (`expected: 2`, confirmed `[1, 3, 5, 6]`), and `Sector source and eight ordered reveals OK`. This is isolated rehearsal evidence; the 403/aborted requests are navigation/revocation-path diagnostics, not a production claim.
- The Rail UI adjustment and assignment-browser assertions are included in this checkpoint; frontend build verification passed. The task remains `in_progress` pending teacher review. No approval or publication is implied by the browser pass.
