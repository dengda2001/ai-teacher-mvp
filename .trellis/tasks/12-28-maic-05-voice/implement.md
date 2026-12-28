# MAIC-05 执行计划

1. [x] 固定 SDK、speech-client 和 voice contract 证据，补齐请求/响应 fixture。
2. [x] 接入独立 TTS/ASR 开关、服务端密钥边界和受限 metadata。
3. [x] 实现播放 token、AbortSignal、迟到响应丢弃和 audio-ended 幂等。
4. [ ] 运行 mock 联调，再由 Luna 执行真 key/无 key 验收与桌面手机页面检查。（mock/无 key 自动测试已完成；真 key 实网与页面检查未执行）
5. [x] 记录失败、成本、回退和可复现命令；未通过保持字幕/键盘默认路径。

## 完成记录（2026-12-28）

- 实现：`app/openmaic_voice.py`（`VoiceController`、TTS/ASR 请求构造、metadata 限制、token/取消/切段/迟到丢弃、`audio_ended` 幂等、ASR 超限与错误回退、key 不可见与缓存隔离）。
- Fixture：`tests/fixtures/openmaic_voice/{tts-request,tts-response,asr-request,asr-response}.json`。
- 文档/规范：`docs/openmaic-voice-contract.md` 第 4 节、`.trellis/spec/backend/openmaic-voice.md`；测试：`tests/test_openmaic_voice.py`；证据：`research/verification.md`。
- 测试：定向 8 项通过；全量 unittest 565 项通过。
- 未验证：真 key 实网 TTS/ASR 验收、真实语音页面/桌面手机/麦克风操作（留待集成环境/Luna）；未宣称通过。
