# MAIC-05 验证记录

## 命令与结果

```bash
# 定向语音测试
.venv/bin/python -m unittest -v tests.test_openmaic_voice
# Ran 8 tests in 0.022s — OK

# 后端全量单元测试（临时 DB，不访问网络，不读写 data/）
.venv/bin/python -m unittest discover -s tests
# Ran 565 tests in 69.517s — OK
```

> 2026-12-28 本机执行结果；全量中的 `ResourceWarning` 为既有测试提示。未改前端、未使用真实 provider/密钥、未运行浏览器页面检查。

## 验收对照

| 验收标准（prd.md） | 证据 |
| --- | --- |
| 无 key、mock、真 key 三种配置可复现；无 key 时课堂完整可学 | `tests/fixtures/openmaic_voice/` 真实字段 fixture；`test_no_key_mock_and_keyed_configs_with_key_invisibility` 覆盖无 key/mock/keyed 配置边界、独立开关、无 key 字幕+原生计时+键盘与文字输入回退；**真 key 实网验收未执行**（无真实 provider/密钥），只验证 keyed 服务端配置边界与密钥不可见 |
| 语音错误回退不阻断课堂，迟到结果不覆盖新场景且继续仅发生一次 | `test_cancel_switch_late_response_discard_and_audio_ended_once`、`test_tts_timeout_provider_error_and_invalid_response_fallbacks`、`test_asr_size_limit_error_and_fallbacks`：取消/切段/迟到 `STALE_RESPONSE` 丢弃、旧音频不覆盖新段、`audio_ended` 当前请求仅首次触发继续、TTS/ASR 错误回退字幕/文字输入 |
| 真实字段、请求/响应示例、录音/metadata 限制、密钥不可见和缓存隔离均有记录 | `docs/openmaic-voice-contract.md` 第 1/4 节（字段、示例、`MAX_RECORDING_BYTES=25MiB`、`MAX_SPEED=4`、metadata 16/64/256、`413 ASR_INPUT_TOO_LARGE`）；`tests/fixtures/openmaic_voice/*.json`；`test_upstream_request_response_fixtures_and_limits`、`test_request_builders_and_metadata_limits`、`test_cache_key_isolation_by_student_course_version_segment_request`、`test_no_key_mock_and_keyed_configs_with_key_invisibility` |

## 边界与未验证项

- 真 key 实网 TTS/ASR 验收（需要真实 provider/网络/密钥）未执行；mock 与 keyed 边界由注入 provider 的确定性测试覆盖，未声称真 key 通过。
- 桌面/手机语音页面、麦克风权限与真实播放设备检查未执行，留待集成环境与 Luna 页面检查。
- 未改现有后端/前端接口与 `docs/openmaic-voice-contract.md` 中上游接口事实；未注册/克隆声音流程。
