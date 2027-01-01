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
