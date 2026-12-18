# Implementation Notes

## Delivered (frontend/ only)

- Replaced old M0 demo files (`src/api.ts`, `src/types.ts`, `src/useSession.ts`, `components/Stage|Outline|Mastery|TracePanel`) with:
  - `src/api/contract.ts` (copy of `docs/frontend-contract/types.ts`)
  - `src/api/sse.ts`, `http.ts`, `client.ts`, `transport.ts`, `mockTransport.ts`
  - `src/mocks/fixtures/01..10*.jsonl` (copies of finalized fixtures)
  - `src/state/lessonReducer.ts`, `useLessonController.ts`, `timing.ts`
  - `src/components/{LoginScreen,OpenLessonScreen,LoadingScreen,ForbiddenScreen,AppHeader,Rail,MobileProgress,Timeline,Dock,Toast}.tsx`
  - `src/App.tsx`, `src/styles.css`, `src/format.ts`
  - Updated `frontend/README.md`.

## Key decisions

- Live mode default; mock only via `VITE_API_MODE=mock` or `?mock=1`. Mock state persisted in `localStorage["ait:mock:v1"]` and synced from storage at transport entry so refresh recovery and multi-tab version conflict work; `reset=1` clears; `scenario=...` / `mockError=...` for state coverage.
- Mock plan/emit engine reuses fixture content (prompts/streams/entries/answers) with rebased timestamps and dynamic deadlines; supports chunked SSE deltas, idempotent replay, single-flight 409, version conflict 409, stream error + same-`action_id` retry, review feedback gate, timeout/review-expired settlement, chapter-complete.
- `HttpApiError extends Error` carries `status` and envelope `snapshot`; helpers `errorStatus/errorSnapshot` bridge to contract `ApiError` typed state.
- Reducer keeps streaming placeholders in `streams` + `streamOrder` keyed by `stream_id`; `turn_completed.snapshot` replaces timeline/prompt/version/deadlines; form identity is `question_id` + attempt epoch (not `prompt_id`).
- Expired state dynamically derived from `server_time_ms + performance.now()` elapsed; lesson expiry takes precedence over review; expired active prompt-null overdue never auto-starts `start`.
- Countdown/visibility resync and focus resync call `GET state`; boot auto-start reuses persisted `sessionStorage` start `action_id` across reload if `expected_version` matches.

## Verification

- `cd frontend && npm run build` → passed (tsc -b + vite build).
- `cd frontend && npm run lint` → passed (oxlint, no output).
- Playwright (cached module, chromium) against `vite preview` (port 5180, mock mode):
  - `/tmp/playwright-smoke.js`: main full journey, example skip, error retry, complete, expired, review-expired, mobile drawer — all passed.
  - `/tmp/playwright-extra.js`: reload resume, multi-tab version conflict, unsupported input, open errors (insufficient_credit/chapter_not_available/chapter_complete), logout — all passed.
  - Asserted no pageerror/console.error, no `undefined` text, diagram asset loaded, dock in mobile viewport.

## Known gaps / notes

- Mock transport is a scripted subset (not a full graph reimplementation): after practice continue it produces summary directly; review-end explain continue yields summary. Live integration depends on backend BFF matching `docs/frontend-api.md` (envelope `snapshot` on 409, SSE framing, review feedback gate, expiry guards).
- Optional `GET /api/trace` exposed via `createTraceClient` but not wired into student UI (per contract debug-only).
- `continue` settle on expired state assumes server timebox guard intercepts `continue` even when not in `prompt.actions` (per §6.5/P4a); if live BFF rejects `continue` for expired prompt without action, need backend alignment.
