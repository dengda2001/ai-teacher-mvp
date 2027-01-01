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
