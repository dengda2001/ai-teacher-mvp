# OpenMAIC Voice Contract (MAIC-05)

## 1. Scope / Trigger

Server-side voice gateway for OpenMAIC speech/transcription integration. Apply when building TTS/ASR request bodies, metadata, recording limits, cancellation/late-response handling, audio-ended idempotency, key visibility or fallback behavior. Contract: `docs/openmaic-voice-contract.md`; implementation: `app/openmaic_voice.py`; tests: `tests/test_openmaic_voice.py`; fixtures: `tests/fixtures/openmaic_voice/`.

## 2. Signatures

- `make_voice_config(tts_provider=None, asr_provider=None, tts_enabled=None, asr_enabled=None, api_key=None, tts_options=None)`.
- `public_capabilities(config)` — browser-safe booleans/fallbacks only; never provider/key.
- `build_tts_request(text, context, ...)` / `build_asr_request(audio_bytes, mime_type, context, ...)`.
- `VoiceController.start_tts(...,)`, `begin_tts`, `complete_tts(token, response)`, `cancel(reason)`, `switch_segment(new_context)`, `on_audio_ended(request_id)`, `transcribe(audio_bytes, mime_type, context, ...)`, `export_state()`.

## 3. Contracts

- Upstream snapshot `de331b9`: `SynthesizeSpeechBody -> {audio(base64), format}`, `TranscribeBody -> {text}`; constants `MAX_RECORDING_BYTES=25*1024*1024`, `MAX_SPEED=4`, metadata limits `16 entries / name<=64 / value<=256` (over-limit dropped).
- Required context fields: `courseId, courseVersion, segmentId, turnId, requestId` (optional `tenantId, studentId`); context metadata added first so required fields survive truncation.
- TTS and ASR switches are independent. No provider/disabled: TTS falls back to subtitles + native timing + keyboard; ASR falls back to text input/keyboard and does not upload.
- Server-only `api_key`: must not appear in `public_capabilities`, controller state, errors, or request metadata.
- TTS token/generation: every begin/start invalidates prior pending or committed token; only current pending token may commit; cancel/switch also invalidates committed audio; late/cancelled responses are discarded (`STALE_RESPONSE`) without overwriting the new segment.
- `on_audio_ended(request_id)` triggers continue at most once for the current committed request; duplicate/stale/old requests return false. Classroom integration accepts `voice.audio_ended` only after a valid current `voice.position` and matching request/segment/turn, with current scene, no lock, no in-progress turn, and `continue` permission.
- ASR over-size -> `413 ASR_INPUT_TOO_LARGE` (no provider call, text-input fallback); provider timeout/error/invalid response -> `mode="text_input"` fallback.
- Cache key includes tenant/student/course/courseVersion/segment/turn/request/kind/digest; never share across courses/versions/students.
- Voice never changes teaching authority/progress/verdict/evidence.

## 4. Validation & Error Matrix

| Condition | Required behavior |
| --- | --- |
| No provider / explicit TTS disabled | `MISSING_PROVIDER` / `VOICE_DISABLED`; subtitles+timing+keyboard fallback, no provider call |
| No/disabled ASR | `text_input` fallback, `uploaded=false` |
| Recording > MAX_RECORDING_BYTES | 413 `ASR_INPUT_TOO_LARGE`, no upload, text-input fallback |
| Provider timeout (`VoiceTimeoutError`) | `TIMEOUT` retryable, subtitles/text-input fallback, classroom continues |
| Provider error/invalid response | Keep stable code/status or `INVALID_RESPONSE`, fallback |
| Late response after cancel/switch/new begin | `discarded=true`, `STALE_RESPONSE`; current segment audio untouched |
| Duplicate `audio_ended` | first current trigger true, duplicate false; old/unknown stale false |
| End before valid current `voice.position`, or after refresh/snapshot/replay/page/breakpoint invalidation | no continue; playback qualification must be reacquired |
| Locked gate, in-progress turn, wrong scene/segment/turn, or missing `continue` permission | no continue; no teaching side effect |
| Keyed config | secret absent from browser/state/errors/metadata |

## 5. Good / Base / Bad Cases

- Good: begin old segment -> switch -> begin/commit new -> late old complete discarded; audio-ended once; ASR error falls back text input.
- Base: no-key config renders subtitles/native timing/keyboard and text input without upload.
- Bad: committing a cancelled token's audio over the new segment, leaking `api_key` in capabilities/state, uploading oversized recording, or firing continue twice on duplicate audio-ended.
- Bad: accepting an end event solely by `request_id`, without a fresh position and current scene/turn/permission checks.

## 6. Tests Required

- Run `tests.test_openmaic_voice` (8 tests: fixtures/limits, metadata sanitization, config matrix/key invisibility, cache isolation, cancel/switch/late discard, audio-ended idempotency, TTS/ASR fallbacks, 413 size limit).
- Run full backend suite.
- Real provider API-key acceptance and desktop/mobile microphone UI checks are not executed here; do not report them as passed.
- MAIC-05 rework evidence is mock/no-key only; no real provider key is assumed or reported as verified.

## 7. Wrong vs Correct

### Wrong

Serialize provider key or config into browser capabilities, reuse old token response after switching segment, or retry upload when recording is too large.

### Correct

Keep keys server-side, validate token + pending state before commit, dedupe audio-ended per current requestId, enforce upstream metadata/recording limits, and fall back to subtitles/keyboard/text input on any voice failure.
