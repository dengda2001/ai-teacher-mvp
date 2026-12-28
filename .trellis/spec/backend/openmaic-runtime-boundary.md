# OpenMAIC Runtime Boundary

## 1. Scope / Trigger

This spec records the verified boundary for the isolated OpenMAIC Runtime baseline at commit `de331b9`. It applies to local runtime experiments only; it is not a production multi-tenant contract.

## 2. Signatures

- Start: `node launcher/next.mjs dev --port 3091` from the extracted Runtime root.
- Health: `GET http://127.0.0.1:3091/api/v1/capabilities`.
- SDK check: `node research/sdk.mjs` with `MAIC_ROOT` pointing at the isolated root.
- Identity: `OWNER_SINGLE_USER=true`, `OWNER_SINGLE_USER_ID=teacher01`.

## 3. Contracts

- Runtime source is extracted from the archive whose SHA-256 is `f086c290373459c0049f0b4da07d1b5ea462ef78a8d5b8345afd9cfad1e609e4`; the archive PAX comment must identify `de331b9dcccf62d51475637292b091ef61f2c6c3`.
- Start with an isolated `HOME`, no `.env*` files, and no API-key values in source, commands, logs, or evidence.
- The baseline is one local teacher identity and one isolated course store. It does not establish multi-user or production authentication.
- `copyCourse` is not an available dependency: the verified response is HTTP `501` / `NOT_IMPLEMENTED`.
- A rendered classroom, export, or playback event is runtime evidence only; it is not a LangGraph teaching decision, mastery record, or formal answer.

## 4. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| Archive hash/PAX comment mismatch | Stop before extraction or startup. |
| Install still running `postinstall` or exit is not `0` | Do not start Runtime; wait for completion or repair install. |
| `.env`, `.env.local`, `.env.development*` exists | Refuse baseline start; remove secrets from the experiment boundary. |
| Port `3091` is occupied | Stop; do not start a second process. |
| `copyCourse` returns `501 NOT_IMPLEMENTED` | Record limitation; never retry as a required integration path. |
| Provider is absent and speech returns `400 MISSING_PROVIDER` | Mark speech unavailable; do not infer audio success from classroom rendering. |

## 5. Good / Base / Bad Cases

- Good: install exits `0`, isolated single-user health reports `teacher01`, import/export recovery preserves the script digest, and the process is stopped cleanly.
- Base: classroom playback and widget behavior can be inspected, but the result remains runtime evidence until a separate teaching gate records it.
- Bad: starting during `postinstall`, reusing a shared `.env`, running two ports against one store, or treating a successful page render as formal learning evidence.

## 6. Tests Required

- Assert archive SHA-256 and PAX comment before extraction.
- Assert health response contract `0.35.0`, runtime `1.7.0`, principal kind `user`, and owner `teacher01`.
- Assert imported scene types and recovery digest; record `copyCourse` as `501/NOT_IMPLEMENTED`.
- Assert no provider is reported as available after `400/MISSING_PROVIDER`.
- Assert port release and absence of `data/runtime/connection.json` after stop.

## 7. Wrong vs Correct

### Wrong

Start while `pnpm install` is still in `postinstall`, or use `copyCourse` to provision a course because the page rendered successfully.

### Correct

Wait for install exit `0`, start the isolated `teacher01` Runtime, verify capabilities and course recovery, and treat `copyCourse`/speech-provider failures as explicit unsupported or unavailable boundaries.
