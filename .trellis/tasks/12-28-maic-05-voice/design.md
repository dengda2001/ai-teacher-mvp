# MAIC-05 设计

以 `docs/openmaic-voice-contract.md` 为契约。浏览器经 `/api` 代理调用 SDK，服务端解析身份、课程 header 和 provider 配置；OpenMAIC 只提供语音呈现/输入，LangGraph 不被语音反向改变。

每段使用 `{courseId, courseVersion, segmentId, turnId, requestId}`。切段/暂停取消旧 AbortSignal，响应提交前校验当前 token；旧音频不得落入新段，`audio-ended` 按 requestId 去重。无 key/provider 错误回退字幕+原生计时/键盘，ASR 错误回退文字输入。

先 mock contract，再做有限真 key 验收；覆盖字段、取消、迟到响应、切段、重复结束事件、录音限制和移动端操作。
