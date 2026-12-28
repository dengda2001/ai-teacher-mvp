# MAIC-05 执行计划

1. 固定 SDK、speech-client 和 voice contract 证据，补齐请求/响应 fixture。
2. 接入独立 TTS/ASR 开关、服务端密钥边界和受限 metadata。
3. 实现播放 token、AbortSignal、迟到响应丢弃和 audio-ended 幂等。
4. 运行 mock 联调，再由 Luna 执行真 key/无 key 验收与桌面手机页面检查。
5. 记录失败、成本、回退和可复现命令；未通过保持字幕/键盘默认路径。
