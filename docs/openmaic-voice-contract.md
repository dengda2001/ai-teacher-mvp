# OpenMAIC 语音契约与课堂回退

> 规划日期：2026-12-28。本文区分上游 Runtime 契约与 ai-teacher-mvp 拟议集成约定；不预设供应商。源码基准固定为 [de331b9](https://github.com/THU-MAIC/OpenMAIC/tree/de331b9dcccf62d51475637292b091ef61f2c6c3)，本地 SDK 以 `/tmp/omaic27/OpenMAIC-main/runtime/contract/generated/sdk.ts` 和 `lib/speech-client.ts` 为准。

## 1. 上游接口（事实）

| API | 方法 | 请求/响应 |
|---|---|---|
| `/api/v1/speech` | `POST` | `SynthesizeSpeechBody` → `{ audio: string, format: string }`；`audio` 是 base64，`format` 例如 `mp3`/`wav` |
| `/api/v1/transcriptions` | `POST` | `TranscribeBody` → `{ text: string }`；输入 `audio` 为 base64，必填 `mimeType`，可选 `fileName/language/preview/metadata` |
| `/api/v1/voices` | `GET` | 可选的已配置声音列表；本阶段不规划注册/克隆声音流程 |

### TTS 请求/响应示例

请求：`POST /api/v1/speech`。`SynthesizeSpeechBody` 的可选字段为 `voice`、`speed`、`providerOptions`、`preview`（`provider` 必填、`model` 可选）、`resumable`、`metadata`；定义见 [Runtime SDK](https://github.com/THU-MAIC/OpenMAIC/blob/de331b9dcccf62d51475637292b091ef61f2c6c3/runtime/contract/generated/sdk.ts#L2215-L2240)。

```json
{"text":"功率与电流平方成正比。","voice":"system-default","speed":1,"resumable":true,"metadata":{"courseId":"stage-SZGeo8sTmuPI","segmentId":"physics-kp1-s2"}}
```

```json
{"audio":"<base64>","format":"mp3"}
```

### ASR 请求/响应示例

请求：`POST /api/v1/transcriptions`。

```json
{"audio":"<base64>","mimeType":"audio/webm","fileName":"question.webm","language":"zh-CN","metadata":{"courseId":"stage-SZGeo8sTmuPI","turnId":"turn-123"}}
```

```json
{"text":"为什么这里要把三分钟换算成一百八十秒？"}
```

`lib/speech-client.ts` 使用 `/api`、cookie 身份和课程 header；metadata 最多 16 项、名称 64 字符、值 256 字符，超限字段丢弃。录音超过 `MAX_RECORDING_BYTES` 返回 `413 ASR_INPUT_TOO_LARGE`。

## 2. 拟议集成约定

- TTS 与可选 ASR 是独立开关。无 key 时默认字幕 + 原生计时/键盘操作；不自动上传录音、不因语音不可用阻断教学。
- 密钥只进服务端配置；浏览器只调用本项目代理 API，不接触 provider key，也不预设供应商。
- 每个请求带课程、版本、段落/turn 的受限 metadata；学生音频、对话、课件版本和缓存按学生/课程/版本隔离。
- 取消、超时、网络异常、切场景和迟到结果必须安全收敛：AbortSignal 取消旧请求，迟到音频不得覆盖新场景；取消或切段会使已提交音频也作废，同一 audio-ended 只触发一次继续播放。
- TTS 失败回退字幕与原生计时；ASR 失败回退文字输入/键盘；mock 联调和真 key 验收分开记录。
- 语音只是呈现/输入通道，LangGraph 仍是教学判定权威；正式题不得因旁路语音泄露答案。

## 3. 验收

验证无 key、mock、有 key 三种配置；覆盖播放、暂停、恢复、切场景、取消、超时、迟到响应、重复结束事件、ASR 超大录音和服务端密钥不可见。任何语音故障都应保持字幕、计时、键盘和课堂主线可用。

## 4. 实现与验证（MAIC-05，2026-12-28）

实现：`app/openmaic_voice.py`（`VoiceController`、请求构造、metadata/录音限制、回退与生命周期）；测试：`tests/test_openmaic_voice.py`；上游字段 fixture：`tests/fixtures/openmaic_voice/{tts-request,tts-response,asr-request,asr-response}.json`。

### 4.1 上游常量（de331b9 源码核实）

- `MAX_RECORDING_BYTES = 25 * 1024 * 1024`（`lib/audio/wav-validate.ts`）；超过时上游等价返回 `413 ASR_INPUT_TOO_LARGE`，本项目网关不发送录音并回退文字输入。
- `MAX_SPEED = 4`（`lib/speech-client.ts`）；TTS `speed` 自动 clamp 到 `4`。
- metadata：最多 16 项、名称 ≤64 字符、值 ≤256 字符，非字符串/超限字段丢弃（`hostMetadata` 语义）；本实现先放课程上下文 `{courseId, courseVersion, segmentId, turnId, requestId}`（可选 `tenantId/studentId`）再合并额外字段并截断。
- 错误回退：无 provider `MISSING_PROVIDER`；显式关闭开关 `VOICE_DISABLED`；超时 `TIMEOUT`（`retryable=true`）；provider 错误保留稳定 code/status；非法响应 `INVALID_RESPONSE`；任何 TTS 失败回退字幕+原生计时/键盘，任何 ASR 失败回退文字输入/键盘。

### 4.2 配置矩阵

| 配置 | 构造 | TTS | ASR | 说明 |
| --- | --- | --- | --- | --- |
| 无 key | `make_voice_config()` | 关闭→字幕+原生计时+键盘 | 关闭→文字输入/键盘，不上传 | 对应 MAIC-01 `400 MISSING_PROVIDER` 基线；课堂主线可用 |
| mock | 注入 `tts_provider/asr_provider` 假函数 | 由开关决定 | 由开关决定（独立） | 无网络、无密钥；`tests/test_openmaic_voice.py` 主路径 |
| keyed（服务端配置） | 注入真实/假 provider + `api_key` | 由开关决定 | 由开关决定（独立） | `public_capabilities`/`export_state`/错误/请求 metadata 均不含 `api_key`；**真 provider 实网验收未执行（无真实密钥/网络），仅验证服务端配置边界与密钥不可见** |

### 4.3 生命周期与幂等

- 请求上下文必填 `{courseId, courseVersion, segmentId, turnId, requestId}`，可选 `tenantId/studentId`；缓存隔离键为 `(tenantId, studentId, courseId, courseVersion, segmentId, turnId, requestId, kind, digest)`，不同学生/课程版本/段落/turn/请求互不共享。
- TTS 每次 `begin_tts`/`start_tts` 递增 token 并使旧 pending/committed 请求取消（`cancel` 等价 AbortSignal）；`complete_tts` 仅当 token 仍为当前且仍 pending 才提交。切段/暂停/取消后的迟到响应返回 `discarded=true, reason="STALE_RESPONSE"`，不覆盖新段当前音频与状态；已提交音频同样作废。
- `on_audio_ended(requestId)`：只有当前已提交请求的 `requestId` 首次结束返回 `continue_trigger=true`；重复结束返回 `duplicate=true, continue_trigger=false`；旧/未提交/已取消请求返回 `stale=true, continue_trigger=false`。
- ASR：录音超限/非法输入不调用 provider；provider 超时/异常/非法响应回退 `mode="text_input"` 与 `fallback{text_input,keyboard}`；无 key 时 `uploaded=false` 不自动上传。
- 语音只呈现/输入，不写教学进度、判题或掌握证据；与 `ClassroomController` 的 `voice.position`/`voice.audio_ended` 事件字段一致。

### 4.4 验证与未验证

- 已验证：mock/无 key/keyed 边界、请求/响应 fixture 字段、metadata/录音限制、取消/切段/迟到丢弃/重复结束、ASR/TTS 回退、密钥不可见与缓存键隔离（`tests.test_openmaic_voice` 8 项，全量 unittest 565 项通过）。
- 未执行：真实供应商 TTS/ASR（真 key）实网验收、桌面/手机语音页面与麦克风权限操作（需真实 provider/集成环境与 Luna 页面检查）；未标记为通过。

### 4.5 MAIC-05 返修验收边界

- 课堂侧必须先收到当前实例的有效 `voice.position`，之后才接受匹配的 `request_id`、`segment_id`、`turn_id` 的 `voice.audio_ended`；未知、未开始、过期、旧段、锁内、存在进行中回合或不允许 `continue` 时均不得继续。
- 刷新恢复需要新的有效 `voice.position`；快照变化、回放、切页或保存断点都会作废当前播放资格。取消/切段已提交音频也作废，迟到结束不得继续或覆盖新段。
- 本次验收仅使用 mock/无 key 自动化证据；未使用或假定真实 provider key。
