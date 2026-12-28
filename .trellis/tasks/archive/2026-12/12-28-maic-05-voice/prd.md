# 语音契约与回退

## Goal

规划原生语音契约、无密钥回退及与课堂播放的联调边界。

## Requirements

- 依赖 MAIC-01 runtime，接 MAIC-04 联调；复用 de331b9 SDK、`/api/v1/speech`、`/api/v1/transcriptions`、`/api/v1/voices` 和 `lib/speech-client.ts`，不预设供应商。
- 密钥仅服务端；TTS 与可选 ASR 独立开关；无 key 默认字幕、原生计时和键盘可用，不自动上传、不阻断教学。
- 取消、超时、切场景、迟到结果和重复 audio-ended 必须幂等收敛；mock 联调与真 key 验收分离。

## Acceptance Criteria

- [ ] 无 key、mock、真 key 三种配置可复现；无 key 时课堂完整可学。（无 key/mock/keyed 配置边界已测试；真 key 实网验收未执行，见 research/verification.md）
- [x] 语音错误回退不阻断课堂，迟到结果不覆盖新场景且继续仅发生一次。
- [x] 真实字段、请求/响应示例、录音/metadata 限制、密钥不可见和缓存隔离均有记录。

## Notes

- Keep `prd.md` focused on requirements, constraints, and acceptance criteria.
- Lightweight tasks can remain PRD-only.
- For complex tasks, add `design.md` for technical design and `implement.md` for execution planning before `task.py start`.
