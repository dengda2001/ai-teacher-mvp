"""MAIC-05 语音契约与回退测试（无 key / mock / keyed 配置边界）。"""
from __future__ import annotations

import base64
import copy
import json
import unittest
from pathlib import Path
from typing import Any

import app.openmaic_voice as voice
from app.openmaic_voice import (
    MAX_METADATA_ENTRIES,
    MAX_METADATA_NAME,
    MAX_METADATA_VALUE,
    MAX_RECORDING_BYTES,
    MAX_SPEED,
    FALLBACK_SUBTITLES,
    FALLBACK_TEXT_INPUT,
    VoiceApiError,
    VoiceController,
    VoiceTimeoutError,
    build_asr_request,
    build_context_metadata,
    build_tts_request,
    cache_key,
    make_voice_config,
    normalize_asr_response,
    normalize_tts_response,
    public_capabilities,
    sanitize_metadata,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/openmaic_voice"


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _context(**overrides: Any) -> dict[str, Any]:
    context = {
        "courseId": "course_math_demo",
        "courseVersion": "1",
        "segmentId": "circles:seg:4",
        "turnId": "t_demo_1",
        "requestId": "req_tts_1",
    }
    context.update(overrides)
    return context


class VoiceContractFixturesTest(unittest.TestCase):
    def test_upstream_request_response_fixtures_and_limits(self):
        tts_request = _fixture("tts-request.json")
        tts_response = _fixture("tts-response.json")
        asr_request = _fixture("asr-request.json")
        asr_response = _fixture("asr-response.json")

        # 上游真实字段：SynthesizeSpeechBody / SynthesizedSpeech
        self.assertTrue(tts_request["text"])
        self.assertIn("speed", tts_request)
        self.assertIn("resumable", tts_request)
        metadata = tts_request["metadata"]
        for field in voice.REQUIRED_CONTEXT_FIELDS:
            self.assertIn(field, metadata)
        normalized_tts = normalize_tts_response(tts_response)
        self.assertTrue(normalized_tts["format"])
        self.assertTrue(base64.b64decode(normalized_tts["audio"], validate=True))
        with self.assertRaises(VoiceApiError) as ctx:
            normalize_tts_response({"audio": "not base64", "format": "mp3"})
        self.assertEqual(ctx.exception.code, "INVALID_RESPONSE")

        # 上游真实字段：TranscribeBody / Transcription
        self.assertTrue(asr_request["audio"])
        self.assertTrue(base64.b64decode(asr_request["audio"], validate=True))
        self.assertEqual(asr_request["mimeType"], "audio/wav")
        for field in ("fileName", "language", "metadata"):
            self.assertIn(field, asr_request)
        self.assertEqual(normalize_asr_response(asr_response), {"text": asr_response["text"]})
        with self.assertRaises(VoiceApiError):
            normalize_asr_response({"text": 123})

        # 常量与上游 speech-client/audio/wav-validate 一致。
        self.assertEqual(MAX_RECORDING_BYTES, 25 * 1024 * 1024)
        self.assertEqual(MAX_SPEED, 4)
        self.assertEqual((MAX_METADATA_ENTRIES, MAX_METADATA_NAME, MAX_METADATA_VALUE), (16, 64, 256))

    def test_request_builders_and_metadata_limits(self):
        context = _context(tenantId="1", studentId="2")
        body = build_tts_request(
            "功率与电流平方成正比。",
            context,
            voice="system-default",
            speed=99,
            provider_options={"tone": "calm"},
            preview={"provider": "custom", "model": "m1"},
            resumable=True,
            extra_metadata={"short": "ok", "x" * (MAX_METADATA_NAME + 1): "drop"},
        )
        self.assertEqual(body["text"], "功率与电流平方成正比。")
        self.assertEqual(body["speed"], MAX_SPEED)  # clamp 到上游上限
        self.assertTrue(body["resumable"])
        self.assertEqual(body["providerOptions"], {"tone": "calm"})
        self.assertEqual(body["preview"], {"provider": "custom", "model": "m1"})
        self.assertEqual(body["metadata"]["courseId"], context["courseId"])
        self.assertEqual(body["metadata"]["segmentId"], context["segmentId"])
        self.assertEqual(body["metadata"]["studentId"], "2")
        self.assertIn("short", body["metadata"])
        self.assertNotIn("x" * (MAX_METADATA_NAME + 1), body["metadata"])
        # 不允许把 key 放进 metadata/public 信息。
        self.assertNotIn("api_key", json.dumps(body, ensure_ascii=False))

        long_name = "n" * (MAX_METADATA_NAME + 1)
        long_value = "v" * (MAX_METADATA_VALUE + 1)
        fields: dict[str, Any] = {f"k{i}": "v" for i in range(MAX_METADATA_ENTRIES)}
        fields.update({long_name: "drop", "long_value": long_value, "non_string": 1, "k0": "v"})
        sanitized, dropped = sanitize_metadata(fields)
        self.assertLessEqual(len(sanitized), MAX_METADATA_ENTRIES)
        self.assertNotIn(long_name, sanitized)
        self.assertNotIn("long_value", sanitized)
        self.assertEqual(dropped, len(fields) - len(sanitized))
        # context 字段优先保留，额外 metadata 不能挤掉必需上下文。
        meta, _ = build_context_metadata(
            _context(), {f"extra{i}": "x" for i in range(30)}
        )
        for field in voice.REQUIRED_CONTEXT_FIELDS:
            self.assertIn(field, meta)
        self.assertLessEqual(len(meta), MAX_METADATA_ENTRIES)

        asr_body = build_asr_request(
            b"RIFFdemo",
            "",
            _context(requestId="req_asr_1"),
            file_name="question.wav",
            language="zh-CN",
            preview={"provider": "custom"},
        )
        self.assertEqual(asr_body["mimeType"], "application/octet-stream")
        self.assertEqual(base64.b64decode(asr_body["audio"]), b"RIFFdemo")
        self.assertEqual(asr_body["fileName"], "question.wav")
        self.assertEqual(asr_body["language"], "zh-CN")
        self.assertEqual(asr_body["metadata"]["requestId"], "req_asr_1")

        with self.assertRaises(ValueError):
            build_tts_request("", context)
        with self.assertRaises(ValueError):
            build_tts_request("hi", _context(turnId=""))
        with self.assertRaises(VoiceApiError) as ctx:
            build_asr_request(
                b"\0" * (MAX_RECORDING_BYTES + 1), "audio/wav", _context()
            )
        self.assertEqual(ctx.exception.code, "ASR_INPUT_TOO_LARGE")
        self.assertEqual(ctx.exception.status, 413)

    def test_cache_key_isolation_by_student_course_version_segment_request(self):
        base = _context(tenantId="1", studentId="2")
        key = cache_key(base, kind="tts", text_or_audio_digest="h1")
        self.assertEqual(len(key), 9)
        other = cache_key(_context(tenantId="1", studentId="3"), kind="tts", text_or_audio_digest="h1")
        self.assertNotEqual(key, other)
        other = cache_key(_context(courseVersion="2"), kind="tts", text_or_audio_digest="h1")
        self.assertNotEqual(key, other)
        other = cache_key(_context(segmentId="circles:seg:5"), kind="tts", text_or_audio_digest="h1")
        self.assertNotEqual(key, other)
        other = cache_key(_context(requestId="req_tts_2"), kind="tts", text_or_audio_digest="h1")
        self.assertNotEqual(key, other)
        other = cache_key(base, kind="asr", text_or_audio_digest="h1")
        self.assertNotEqual(key, other)


class VoiceControllerTest(unittest.TestCase):
    def test_no_key_mock_and_keyed_configs_with_key_invisibility(self):
        # 1) 无 key：TTS/ASR 都关闭，回退字幕+原生计时/键盘与文字输入。
        no_key = make_voice_config()
        caps = public_capabilities(no_key)
        self.assertFalse(caps["tts"]["enabled"])
        self.assertEqual(caps["tts"]["fallback"], "subtitles")
        self.assertTrue(caps["tts"]["native_timing"])
        self.assertTrue(caps["tts"]["keyboard"])
        self.assertFalse(caps["asr"]["enabled"])
        self.assertEqual(caps["asr"]["fallback"], "text_input")
        ctrl = VoiceController(no_key)
        res = ctrl.start_tts(_context(), "讲解文本")
        self.assertEqual(res["mode"], "subtitles")
        self.assertFalse(res["committed"])
        self.assertEqual(res["reason"], "MISSING_PROVIDER")
        self.assertEqual(res["fallback"], FALLBACK_SUBTITLES)
        self.assertIsNone(res["audio"])
        asr = ctrl.transcribe(b"audio", "audio/wav", _context(requestId="req_asr_1"))
        self.assertEqual(asr["mode"], "text_input")
        self.assertFalse(asr["uploaded"])
        self.assertEqual(asr["fallback"], FALLBACK_TEXT_INPUT)
        self.assertIsNone(asr["text"])

        # 2) mock：注入 fake provider，TTS/ASR 独立开关可分别开启。
        tts_tts_response = _fixture("tts-response.json")
        calls: list[dict[str, Any]] = []

        def tts_provider(body: dict[str, Any]) -> dict[str, Any]:
            calls.append(body)
            return copy.deepcopy(tts_tts_response)

        def asr_provider(body: dict[str, Any]) -> dict[str, Any]:
            calls.append({"asr": True, "metadata": body["metadata"]})
            return {"text": "识别出的问题"}

        tts_only = VoiceController(make_voice_config(tts_provider=tts_provider))
        caps_tts_only = public_capabilities(tts_only.config)
        self.assertTrue(caps_tts_only["tts"]["enabled"])
        self.assertFalse(caps_tts_only["asr"]["enabled"])
        tts_result = tts_only.start_tts(
            _context(), "讲解文本", voice="system-default", extra_metadata={"k": "v"}
        )
        self.assertTrue(tts_result["committed"])
        self.assertEqual(tts_result["format"], "mp3")
        self.assertEqual(tts_result["audio"], tts_tts_response["audio"])
        self.assertEqual(calls[-1]["metadata"]["courseId"], "course_math_demo")
        self.assertEqual(calls[-1]["metadata"]["segmentId"], "circles:seg:4")
        asr_fallback = tts_only.transcribe(b"a", "audio/wav", _context(requestId="r_asr"))
        self.assertFalse(asr_fallback["uploaded"])
        self.assertEqual(asr_fallback["mode"], "text_input")

        asr_only = VoiceController(make_voice_config(asr_provider=asr_provider))
        self.assertFalse(public_capabilities(asr_only.config)["tts"]["enabled"])
        self.assertTrue(public_capabilities(asr_only.config)["asr"]["enabled"])
        asr_result = asr_only.transcribe(
            b"audio",
            "audio/wav",
            _context(requestId="req_asr_1"),
            file_name="question.wav",
            language="zh-CN",
        )
        self.assertEqual(asr_result["mode"], "transcription")
        self.assertEqual(asr_result["text"], "识别出的问题")
        self.assertTrue(asr_result["uploaded"])

        # 3) keyed（服务端配置注入 key）：浏览器能力/状态/错误不包含密钥。
        secret = "sk-super-secret-voice-key-xyz"
        keyed_config = make_voice_config(
            tts_provider=tts_provider,
            asr_provider=asr_provider,
            api_key=secret,
        )
        keyed = VoiceController(keyed_config)
        keyed.start_tts(_context(), "讲解文本")
        keyed.transcribe(b"audio", "audio/wav", _context(requestId="req_asr_2"))
        # 模拟 provider 报错路径，错误记录同样不得泄漏密钥。
        def failing_provider(body: dict[str, Any]) -> dict[str, Any]:
            raise VoiceApiError("PROVIDER_AUTH_FAILED", status=401)

        failing = VoiceController(
            make_voice_config(tts_provider=failing_provider, api_key=secret)
        )
        self.assertEqual(failing.start_tts(_context(), "讲解文本")["mode"], "subtitles")
        browser_payload = json.dumps(
            public_capabilities(keyed_config), ensure_ascii=False
        )
        state_payload = json.dumps(keyed.export_state(), ensure_ascii=False)
        error_payload = json.dumps(failing.export_state(), ensure_ascii=False)
        provider_payload = json.dumps(calls, ensure_ascii=False)
        for payload in (browser_payload, state_payload, error_payload, provider_payload):
            self.assertNotIn(secret, payload)
            self.assertNotIn("api_key", payload)


class VoiceLifecycleTest(unittest.TestCase):
    def _controller(self) -> VoiceController:
        # 仅启用 TTS 边界测试；provider 用 begin/complete 手动驱动。
        return VoiceController(
            make_voice_config(tts_provider=lambda body: _fixture("tts-response.json"))
        )

    def test_cancel_or_switch_invalidates_committed_audio_before_next_request(self):
        for operation in ("pause", "switch"):
            with self.subTest(operation=operation):
                ctrl = self._controller()
                begin = ctrl.begin_tts(_context(requestId="old"), "旧段")
                ctrl.complete_tts(begin["token"], _fixture("tts-response.json"))
                if operation == "pause":
                    result = ctrl.cancel()
                else:
                    result = ctrl.switch_segment(_context(segmentId="next", requestId="new"))
                self.assertTrue(result["cancelled"])
                self.assertFalse(ctrl.cancel()["cancelled"])
                self.assertTrue(ctrl.on_audio_ended("old")["stale"])
                self.assertFalse(ctrl.on_audio_ended("old")["continue_trigger"])
                self.assertEqual(ctrl.state["ended_requests"], [])

    def test_cancel_switch_late_response_discard_and_audio_ended_once(self):
        ctrl = self._controller()
        old_ctx = _context(
            tenantId="1", studentId="2", segmentId="circles:seg:4", requestId="req_old"
        )
        new_ctx = _context(
            tenantId="1", studentId="2", segmentId="circles:seg:5", requestId="req_new"
        )
        old_begin = ctrl.begin_tts(old_ctx, "旧段讲解")
        self.assertEqual(old_begin["request"]["status"], "pending")
        # 切段取消旧请求，再启动新段请求。
        switched = ctrl.switch_segment(new_ctx)
        self.assertTrue(switched["cancelled"])
        self.assertEqual(switched["request_id"], "req_old")
        self.assertEqual(switched["segment_id"], "circles:seg:5")
        new_begin = ctrl.begin_tts(new_ctx, "新段讲解")
        new_resp = _fixture("tts-response.json")
        committed_new = ctrl.complete_tts(new_begin["token"], new_resp)
        self.assertTrue(committed_new["committed"])
        self.assertEqual(committed_new["request_id"], "req_new")
        # 旧响应迟到：被丢弃，不覆盖新段音频/状态。
        late = ctrl.complete_tts(
            old_begin["token"], {"audio": base64.b64encode(b"old-audio").decode(), "format": "wav"}
        )
        self.assertFalse(late["committed"])
        self.assertTrue(late["discarded"])
        self.assertEqual(late["reason"], "STALE_RESPONSE")
        current = ctrl.state["current_request"]
        self.assertEqual(current["request_id"], "req_new")
        self.assertEqual(current["status"], "committed")
        self.assertEqual(current["audio"], new_resp["audio"])
        self.assertEqual(current["format"], new_resp["format"])
        self.assertEqual(ctrl.state["tts_last"]["request_id"], "req_new")
        self.assertEqual(len(ctrl.state["discarded"]), 1)

        # audio-ended：当前请求只触发一次继续；旧请求不触发。
        self.assertFalse(ctrl.on_audio_ended("req_old")["continue_trigger"])
        self.assertTrue(ctrl.on_audio_ended("req_old")["stale"])
        first = ctrl.on_audio_ended("req_new")
        self.assertTrue(first["continue_trigger"])
        self.assertFalse(first["duplicate"])
        second = ctrl.on_audio_ended("req_new")
        self.assertFalse(second["continue_trigger"])
        self.assertTrue(second["duplicate"])

        # 取消后迟到响应也被丢弃；取消会清除当前播放上下文。
        ctrl2 = self._controller()
        ctx = _context(requestId="req_cancel")
        begin = ctrl2.begin_tts(ctx, "取消测试")
        cancelled = ctrl2.cancel("pause")
        self.assertTrue(cancelled["cancelled"])
        self.assertEqual(cancelled["request_id"], "req_cancel")
        discarded = ctrl2.complete_tts(begin["token"], _fixture("tts-response.json"))
        self.assertTrue(discarded["discarded"])
        self.assertEqual(discarded["reason"], "STALE_RESPONSE")
        self.assertFalse(ctrl2.on_audio_ended("req_cancel")["continue_trigger"])

    def test_tts_timeout_provider_error_and_invalid_response_fallbacks(self):
        def timeout_provider(body: dict[str, Any]) -> dict[str, Any]:
            raise VoiceTimeoutError()

        ctrl = VoiceController(make_voice_config(tts_provider=timeout_provider))
        res = ctrl.start_tts(_context(requestId="req_timeout"), "超时文本")
        self.assertEqual(res["mode"], "subtitles")
        self.assertFalse(res["committed"])
        self.assertEqual(res["reason"], "TIMEOUT")
        self.assertEqual(res["fallback"], FALLBACK_SUBTITLES)
        self.assertTrue(ctrl.state["errors"][-1]["retryable"])

        def error_provider(body: dict[str, Any]) -> dict[str, Any]:
            raise VoiceApiError("PROVIDER_AUTH_FAILED", status=401)

        ctrl2 = VoiceController(make_voice_config(tts_provider=error_provider))
        res2 = ctrl2.start_tts(_context(requestId="req_err"), "错误文本")
        self.assertEqual(res2["mode"], "subtitles")
        self.assertEqual(res2["reason"], "PROVIDER_AUTH_FAILED")
        self.assertEqual(ctrl2.state["errors"][-1]["status"], 401)

        def invalid_provider(body: dict[str, Any]) -> dict[str, Any]:
            return {"audio": "", "format": "mp3"}

        ctrl3 = VoiceController(make_voice_config(tts_provider=invalid_provider))
        res3 = ctrl3.start_tts(_context(requestId="req_invalid"), "非法响应")
        self.assertEqual(res3["mode"], "subtitles")
        self.assertEqual(res3["reason"], "INVALID_RESPONSE")
        self.assertTrue(res3["fallback"]["subtitle"])

        # 回退后下一次请求仍可正常播放。
        ctrl4 = VoiceController(
            make_voice_config(
                tts_provider=lambda body: _fixture("tts-response.json")
            )
        )
        self.assertTrue(ctrl4.start_tts(_context(requestId="req_ok"), "正常文本")["committed"])

    def test_tts_disabled_start_cancels_old_and_keeps_subtitles(self):
        ctrl = self._controller()
        old = ctrl.begin_tts(_context(requestId="req_old"), "旧段讲解")
        # 关闭 TTS 开关（即使有 provider）时直接回退字幕。
        disabled = VoiceController(
            make_voice_config(
                tts_provider=lambda body: _fixture("tts-response.json"),
                tts_enabled=False,
            )
        )
        disabled.state["pending"] = {"1": {"request_id": "r", "status": "pending"}}
        disabled.state["current_request"] = disabled.state["pending"]["1"]
        res = disabled.start_tts(_context(requestId="req_disabled"), "文本")
        self.assertEqual(res["mode"], "subtitles")
        self.assertEqual(res["reason"], "VOICE_DISABLED")
        self.assertTrue(res["fallback"]["native_timing"])
        self.assertEqual(disabled.state["current_request"]["status"], "cancelled")
        # 旧 begin 在另一个 controller 中仍按 token 语义可识别。
        self.assertEqual(old["request"]["status"], "pending")

    def test_asr_size_limit_error_and_fallbacks(self):
        # 超大录音：不调用 provider，返回 413 ASR_INPUT_TOO_LARGE + 文字输入回退。
        called: list[dict[str, Any]] = []

        def provider(body: dict[str, Any]) -> dict[str, Any]:
            called.append(body)
            return {"text": "ok"}

        ctrl = VoiceController(make_voice_config(asr_provider=provider))
        too_large = b"\0" * (MAX_RECORDING_BYTES + 1)
        res = ctrl.transcribe(too_large, "audio/wav", _context(requestId="req_too_large"))
        self.assertEqual(res["mode"], "text_input")
        self.assertFalse(res["uploaded"])
        self.assertEqual(res["error"], {"code": "ASR_INPUT_TOO_LARGE", "status": 413})
        self.assertEqual(res["fallback"], FALLBACK_TEXT_INPUT)
        self.assertEqual(called, [])
        self.assertEqual(ctrl.state["errors"][-1]["code"], "ASR_INPUT_TOO_LARGE")
        self.assertEqual(ctrl.state["errors"][-1]["status"], 413)

        # provider timeout/异常：回退文字输入，不阻断课堂。
        def timeout_provider(body: dict[str, Any]) -> dict[str, Any]:
            raise VoiceTimeoutError()

        ctrl2 = VoiceController(make_voice_config(asr_provider=timeout_provider))
        res2 = ctrl2.transcribe(b"audio", "audio/webm", _context(requestId="req_asr_timeout"))
        self.assertEqual(res2["mode"], "text_input")
        self.assertTrue(res2["uploaded"])
        self.assertEqual(res2["reason"], "TIMEOUT")
        self.assertEqual(res2["fallback"], FALLBACK_TEXT_INPUT)
        self.assertIsNone(res2["text"])

        # provider 非法响应回退。
        ctrl3 = VoiceController(
            make_voice_config(asr_provider=lambda body: {"text": None})
        )
        res3 = ctrl3.transcribe(b"audio", "audio/webm", _context(requestId="req_asr_bad"))
        self.assertEqual(res3["mode"], "text_input")
        self.assertEqual(res3["reason"], "INVALID_RESPONSE")

        # 无 key：不调用/不上传，直接文字输入。
        ctrl4 = VoiceController(make_voice_config())
        res4 = ctrl4.transcribe(b"audio", "audio/webm", _context(requestId="req_no_key"))
        self.assertFalse(res4["uploaded"])
        self.assertEqual(res4["mode"], "text_input")
        self.assertEqual(res4["reason"], "MISSING_PROVIDER")


if __name__ == "__main__":
    unittest.main()
