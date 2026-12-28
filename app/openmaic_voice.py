"""MAIC-05 OpenMAIC 语音契约与回退网关（纯内存、可 mock）。

以 docs/openmaic-voice-contract.md 为契约：TTS/ASR 独立开关；密钥只在服务端配置，
不出现在浏览器能力/网关状态/错误中；无 key 默认字幕+原生计时/键盘且不上传录音；
每段请求携带 {courseId, courseVersion, segmentId, turnId, requestId} 受限 metadata；
切段/取消/超时/迟到响应/重复 audio-ended 幂等收敛，语音不反向改变 LangGraph 教学真相。
"""
from __future__ import annotations

import base64
import copy
import hashlib
from typing import Any, Callable

VOICE_CONTRACT_VERSION = "openmaic-voice/1"
UPSTREAM_SNAPSHOT = "de331b9dcccf62d51475637292b091ef61f2c6c3"

MAX_RECORDING_BYTES = 25 * 1024 * 1024
MAX_SPEED = 4
MAX_METADATA_ENTRIES = 16
MAX_METADATA_NAME = 64
MAX_METADATA_VALUE = 256
REQUIRED_CONTEXT_FIELDS = (
    "courseId",
    "courseVersion",
    "segmentId",
    "turnId",
    "requestId",
)
TTS_OPTIONAL_FIELDS = (
    "voice",
    "speed",
    "providerOptions",
    "preview",
    "resumable",
)
ASR_OPTIONAL_FIELDS = ("fileName", "language", "preview")

FALLBACK_SUBTITLES = {
    "subtitle": True,
    "native_timing": True,
    "keyboard": True,
}
FALLBACK_TEXT_INPUT = {
    "text_input": True,
    "keyboard": True,
}


class VoiceApiError(Exception):
    """语音上游错误/拒绝（带稳定错误码与可选 HTTP 状态）。"""

    def __init__(
        self,
        code: str,
        *,
        status: int | None = None,
        retryable: bool = False,
        message: str = "",
    ) -> None:
        super().__init__(message or code)
        self.code = code
        self.status = status
        self.retryable = retryable


class VoiceTimeoutError(VoiceApiError):
    """语音 provider 超时；调用方应回退字幕/文字输入，不阻断课堂。"""

    def __init__(self, message: str = "timeout") -> None:
        super().__init__("TIMEOUT", retryable=True, message=message)


def make_voice_config(
    *,
    tts_provider: Callable[..., Any] | None = None,
    asr_provider: Callable[..., Any] | None = None,
    tts_enabled: bool | None = None,
    asr_enabled: bool | None = None,
    api_key: str | None = None,
    tts_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造服务端语音配置；TTS 与 ASR 独立开关，provider 缺失时自动关闭。"""
    tts_on = True if tts_enabled is None else bool(tts_enabled)
    asr_on = True if asr_enabled is None else bool(asr_enabled)
    return {
        "tts_enabled": tts_on,
        "asr_enabled": asr_on,
        "tts_provider": tts_provider,
        "asr_provider": asr_provider,
        "tts_options": copy.deepcopy(tts_options or {}),
        # 服务端配置字段；任何 public 输出/状态/错误都不得包含它。
        "api_key": api_key,
    }


def public_capabilities(config: dict[str, Any]) -> dict[str, Any]:
    """返回给浏览器的能力声明，不包含 provider/key 等密钥信息。"""
    tts_enabled = bool(config.get("tts_enabled") and config.get("tts_provider"))
    asr_enabled = bool(config.get("asr_enabled") and config.get("asr_provider"))
    return {
        "voice_contract_version": VOICE_CONTRACT_VERSION,
        "tts": {
            "enabled": tts_enabled,
            "fallback": None if tts_enabled else "subtitles",
            "native_timing": True,
            "keyboard": True,
        },
        "asr": {
            "enabled": asr_enabled,
            "fallback": None if asr_enabled else "text_input",
            "keyboard": True,
        },
    }


def validate_voice_context(context: dict[str, Any]) -> dict[str, str]:
    if not isinstance(context, dict):
        raise ValueError("voice context must be an object")
    out: dict[str, str] = {}
    for field in REQUIRED_CONTEXT_FIELDS:
        value = context.get(field)
        if value is None or not str(value).strip():
            raise ValueError(f"voice context requires {field}")
        out[field] = str(value)
    # 可选身份/隔离字段保留为字符串（不强制 required）。
    for key in ("tenantId", "studentId"):
        if context.get(key) is not None and str(context[key]).strip():
            out[key] = str(context[key])
    return out


def sanitize_metadata(
    fields: dict[str, Any] | None,
) -> tuple[dict[str, str], int]:
    """按上游 speech-client 限制过滤 metadata：<=16 项、name<=64、value<=256；超限丢弃。"""
    if not isinstance(fields, dict):
        return {}, 0
    entries = list(fields.items())
    taken: dict[str, str] = {}
    for name, value in entries:
        if not isinstance(name, str) or not isinstance(value, str):
            continue
        if len(name) > MAX_METADATA_NAME or len(value) > MAX_METADATA_VALUE:
            continue
        if len(taken) >= MAX_METADATA_ENTRIES:
            break
        taken[name] = value
    dropped = len(entries) - len(taken)
    return taken, dropped


def build_context_metadata(
    context: dict[str, Any],
    extra_metadata: dict[str, Any] | None = None,
) -> tuple[dict[str, str], int]:
    normalized = validate_voice_context(context)
    merged: dict[str, Any] = dict(normalized)
    if isinstance(extra_metadata, dict):
        merged.update(extra_metadata)
    return sanitize_metadata(merged)


def build_tts_request(
    text: str,
    context: dict[str, Any],
    *,
    voice: str | None = None,
    speed: float | None = None,
    provider_options: dict[str, Any] | None = None,
    preview: dict[str, Any] | None = None,
    resumable: bool | None = None,
    extra_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造 POST /api/v1/speech 的 SynthesizeSpeechBody。"""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("text is required")
    metadata, _dropped = build_context_metadata(context, extra_metadata)
    body: dict[str, Any] = {"text": text}
    if voice is not None:
        body["voice"] = str(voice)
    if speed is not None:
        if not isinstance(speed, (int, float)) or isinstance(speed, bool) or speed <= 0:
            raise ValueError("speed must be positive")
        body["speed"] = min(float(speed), float(MAX_SPEED))
    if provider_options is not None:
        body["providerOptions"] = copy.deepcopy(provider_options)
    if preview is not None:
        if not isinstance(preview, dict) or not preview.get("provider"):
            raise ValueError("preview requires provider")
        body["preview"] = copy.deepcopy(preview)
    if resumable is not None:
        body["resumable"] = bool(resumable)
    body["metadata"] = metadata
    return body


def build_asr_request(
    audio_bytes: bytes,
    mime_type: str,
    context: dict[str, Any],
    *,
    file_name: str | None = None,
    language: str | None = None,
    preview: dict[str, Any] | None = None,
    extra_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造 POST /api/v1/transcriptions 的 TranscribeBody；超限抛出 413。"""
    if not isinstance(audio_bytes, (bytes, bytearray, memoryview)):
        raise ValueError("audio_bytes must be bytes-like")
    if len(audio_bytes) > MAX_RECORDING_BYTES:
        raise VoiceApiError(
            "ASR_INPUT_TOO_LARGE", status=413, message="recording exceeds MAX_RECORDING_BYTES"
        )
    if not isinstance(mime_type, str) or not mime_type.strip():
        mime_type = "application/octet-stream"
    metadata, _dropped = build_context_metadata(context, extra_metadata)
    body: dict[str, Any] = {
        "audio": base64.b64encode(bytes(audio_bytes)).decode("ascii"),
        "mimeType": mime_type,
        "metadata": metadata,
    }
    if file_name is not None:
        body["fileName"] = str(file_name)
    if language is not None:
        body["language"] = str(language)
    if preview is not None:
        if not isinstance(preview, dict) or not preview.get("provider"):
            raise ValueError("preview requires provider")
        body["preview"] = copy.deepcopy(preview)
    return body


def normalize_tts_response(response: Any) -> dict[str, str]:
    if not isinstance(response, dict):
        raise VoiceApiError("INVALID_RESPONSE", message="TTS response must be an object")
    audio = response.get("audio")
    fmt = response.get("format")
    if not isinstance(audio, str) or not audio.strip():
        raise VoiceApiError("INVALID_RESPONSE", message="TTS response requires base64 audio")
    if not isinstance(fmt, str) or not fmt.strip():
        raise VoiceApiError("INVALID_RESPONSE", message="TTS response requires format")
    try:
        base64.b64decode(audio, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise VoiceApiError("INVALID_RESPONSE", message="TTS audio is not valid base64") from exc
    return {"audio": audio, "format": fmt}


def normalize_asr_response(response: Any) -> dict[str, str]:
    if not isinstance(response, dict) or not isinstance(response.get("text"), str):
        raise VoiceApiError("INVALID_RESPONSE", message="ASR response requires text")
    return {"text": response["text"]}


def cache_key(
    context: dict[str, Any],
    *,
    kind: str,
    text_or_audio_digest: str = "",
) -> tuple[str, ...]:
    """缓存隔离键：按租户/学生/课程/版本/段落/turn/请求与内容摘要隔离。"""
    normalized = validate_voice_context(context)
    return (
        str(normalized.get("tenantId", "")),
        str(normalized.get("studentId", "")),
        normalized["courseId"],
        normalized["courseVersion"],
        normalized["segmentId"],
        normalized["turnId"],
        normalized["requestId"],
        kind,
        text_or_audio_digest,
    )


class VoiceController:
    """单个课次的语音播放/录音网关；TTS 与 ASR 状态互不阻塞，也不触碰教学进度。"""

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.state: dict[str, Any] = {
            "generation": 0,
            "active_context": None,
            "current_request": None,
            "pending": {},
            "cancelled": [],
            "discarded": [],
            "ended_requests": [],
            "errors": [],
            "cache_keys": [],
            "tts_last": None,
            "asr_last": None,
        }

    def export_state(self) -> dict[str, Any]:
        return copy.deepcopy(self.state)

    def _record_error(self, operation: str, exc: Exception, request_id: str | None = None) -> None:
        code = getattr(exc, "code", type(exc).__name__)
        status = getattr(exc, "status", None)
        self.state["errors"].append(
            {
                "operation": operation,
                "code": str(code),
                "status": status,
                "retryable": bool(getattr(exc, "retryable", False)),
                "request_id": request_id,
            }
        )

    def _cancel_active(self, reason: str) -> dict[str, Any] | None:
        current = self.state["current_request"]
        self.state["generation"] += 1
        if isinstance(current, dict) and current.get("status") in ("pending", "committed"):
            current["status"] = "cancelled"
            current["cancel_reason"] = reason
            self.state["cancelled"].append(
                {"request_id": current.get("request_id"), "reason": reason}
            )
            return current
        return None

    # ------------------------------------------------------------ TTS
    def begin_tts(
        self,
        context: dict[str, Any],
        text: str,
        *,
        voice: str | None = None,
        speed: float | None = None,
        provider_options: dict[str, Any] | None = None,
        preview: dict[str, Any] | None = None,
        resumable: bool | None = None,
        extra_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """为一次 TTS 请求建立 token（用于取消/切段/迟到响应校验）。"""
        normalized = validate_voice_context(context)
        body = build_tts_request(
            text,
            normalized,
            voice=voice,
            speed=speed,
            provider_options=provider_options,
            preview=preview,
            resumable=resumable,
            extra_metadata=extra_metadata,
        )
        self._cancel_active("superseded")
        token = int(self.state["generation"])
        request = {
            "request_id": normalized["requestId"],
            "token": token,
            "context": normalized,
            "status": "pending",
            "audio": None,
            "format": None,
            "body_hash": hashlib.sha256(
                (text + str(normalized.get("segmentId"))).encode("utf-8")
            ).hexdigest()[:16],
        }
        self.state["current_request"] = request
        self.state["pending"][str(token)] = request
        self.state["active_context"] = normalized
        key = cache_key(normalized, kind="tts", text_or_audio_digest=request["body_hash"])
        if list(key) not in self.state["cache_keys"]:
            self.state["cache_keys"].append(list(key))
        return {"token": token, "request": copy.deepcopy(request), "body": body}

    def start_tts(
        self,
        context: dict[str, Any],
        text: str,
        *,
        voice: str | None = None,
        speed: float | None = None,
        provider_options: dict[str, Any] | None = None,
        preview: dict[str, Any] | None = None,
        resumable: bool | None = None,
        extra_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """无 key 回退字幕；有 provider 时调用并校验迟到/错误后提交。"""
        normalized = validate_voice_context(context)
        provider = self.config.get("tts_provider")
        if not self.config.get("tts_enabled") or provider is None:
            self._cancel_active("unavailable")
            self.state["active_context"] = normalized
            result = {
                "mode": "subtitles",
                "committed": False,
                "discarded": False,
                "request_id": normalized["requestId"],
                "reason": "VOICE_DISABLED" if not self.config.get("tts_enabled") else "MISSING_PROVIDER",
                "audio": None,
                "format": None,
                "fallback": dict(FALLBACK_SUBTITLES),
            }
            self.state["tts_last"] = copy.deepcopy(result)
            return result
        started = self.begin_tts(
            normalized,
            text,
            voice=voice,
            speed=speed,
            provider_options=provider_options,
            preview=preview,
            resumable=resumable,
            extra_metadata=extra_metadata,
        )
        token = started["token"]
        try:
            response = provider(copy.deepcopy(started["body"]))
        except Exception as exc:  # noqa: BLE001 - 任何 provider 失败都回退，不阻断课堂
            request = self.state["pending"].get(str(token))
            if isinstance(request, dict) and request.get("status") == "pending":
                request["status"] = "failed"
            self._record_error("tts", exc, normalized["requestId"])
            result = {
                "mode": "subtitles",
                "committed": False,
                "discarded": False,
                "request_id": normalized["requestId"],
                "reason": getattr(exc, "code", type(exc).__name__),
                "audio": None,
                "format": None,
                "fallback": dict(FALLBACK_SUBTITLES),
            }
            self.state["tts_last"] = copy.deepcopy(result)
            return result
        return self.complete_tts(token, response)

    def complete_tts(self, token: int, response: Any) -> dict[str, Any]:
        """提交 provider 响应：仅当前 token 且仍 pending 才接受；迟到/取消响应丢弃。"""
        request = self.state["pending"].get(str(token))
        current = self.state["current_request"]
        stale = (
            request is None
            or int(self.state["generation"]) != int(token)
            or current is not request
            or request.get("status") != "pending"
        )
        if stale:
            request_id = request.get("request_id") if isinstance(request, dict) else None
            self.state["discarded"].append(
                {"request_id": request_id, "token": token, "reason": "STALE_RESPONSE"}
            )
            result = {
                "mode": "discarded",
                "committed": False,
                "discarded": True,
                "request_id": request_id,
                "reason": "STALE_RESPONSE",
                "audio": None,
                "format": None,
            }
            return result
        try:
            normalized = normalize_tts_response(response)
        except Exception as exc:  # noqa: BLE001
            request["status"] = "failed"
            self._record_error("tts", exc, request.get("request_id"))
            result = {
                "mode": "subtitles",
                "committed": False,
                "discarded": False,
                "request_id": request.get("request_id"),
                "reason": getattr(exc, "code", type(exc).__name__),
                "audio": None,
                "format": None,
                "fallback": dict(FALLBACK_SUBTITLES),
            }
            self.state["tts_last"] = copy.deepcopy(result)
            return result
        request["status"] = "committed"
        request["audio"] = normalized["audio"]
        request["format"] = normalized["format"]
        result = {
            "mode": "voice",
            "committed": True,
            "discarded": False,
            "request_id": request["request_id"],
            "reason": None,
            "audio": normalized["audio"],
            "format": normalized["format"],
            "fallback": None,
        }
        self.state["tts_last"] = copy.deepcopy(result)
        return result

    def cancel(self, reason: str = "pause") -> dict[str, Any]:
        cancelled = self._cancel_active(reason)
        self.state["active_context"] = None
        return {
            "cancelled": cancelled is not None,
            "request_id": cancelled.get("request_id") if cancelled else None,
            "reason": reason,
        }

    def switch_segment(self, new_context: dict[str, Any]) -> dict[str, Any]:
        """切段：取消旧 AbortSignal 等价 token，旧响应之后的提交会被丢弃。"""
        normalized = validate_voice_context(new_context)
        result = self.cancel("segment_switch")
        self.state["active_context"] = normalized
        result["segment_id"] = normalized["segmentId"]
        return result

    def on_audio_ended(self, request_id: str) -> dict[str, Any]:
        """当前已提交音频结束才触发一次继续；旧请求/重复结束不触发。"""
        ended = self.state["ended_requests"]
        current = self.state["current_request"]
        if request_id in ended:
            return {
                "continue_trigger": False,
                "duplicate": True,
                "stale": False,
                "request_id": request_id,
            }
        if (
            not isinstance(current, dict)
            or current.get("status") != "committed"
            or current.get("request_id") != request_id
        ):
            return {
                "continue_trigger": False,
                "duplicate": False,
                "stale": True,
                "request_id": request_id,
            }
        current["status"] = "ended"
        ended.append(request_id)
        return {
            "continue_trigger": True,
            "duplicate": False,
            "stale": False,
            "request_id": request_id,
        }

    # ------------------------------------------------------------ ASR
    def transcribe(
        self,
        audio_bytes: bytes,
        mime_type: str,
        context: dict[str, Any],
        *,
        file_name: str | None = None,
        language: str | None = None,
        preview: dict[str, Any] | None = None,
        extra_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        normalized = validate_voice_context(context)
        provider = self.config.get("asr_provider")
        if not self.config.get("asr_enabled") or provider is None:
            result = {
                "mode": "text_input",
                "text": None,
                "uploaded": False,
                "reason": (
                    "VOICE_DISABLED"
                    if not self.config.get("asr_enabled")
                    else "MISSING_PROVIDER"
                ),
                "error": None,
                "fallback": dict(FALLBACK_TEXT_INPUT),
            }
            self.state["asr_last"] = copy.deepcopy(result)
            return result
        try:
            body = build_asr_request(
                audio_bytes,
                mime_type,
                normalized,
                file_name=file_name,
                language=language,
                preview=preview,
                extra_metadata=extra_metadata,
            )
        except Exception as exc:  # noqa: BLE001 - 录音超限/非法不发上传，回退文字输入
            self._record_error("asr", exc, normalized["requestId"])
            result = {
                "mode": "text_input",
                "text": None,
                "uploaded": False,
                "reason": getattr(exc, "code", type(exc).__name__),
                "error": {
                    "code": getattr(exc, "code", type(exc).__name__),
                    "status": getattr(exc, "status", None),
                },
                "fallback": dict(FALLBACK_TEXT_INPUT),
            }
            self.state["asr_last"] = copy.deepcopy(result)
            return result
        digest = hashlib.sha256(bytes(audio_bytes)).hexdigest()[:16]
        key = cache_key(normalized, kind="asr", text_or_audio_digest=digest)
        if list(key) not in self.state["cache_keys"]:
            self.state["cache_keys"].append(list(key))
        try:
            response = provider(body)
            text = normalize_asr_response(response)["text"]
        except Exception as exc:  # noqa: BLE001 - ASR 失败回退文字输入/键盘
            self._record_error("asr", exc, normalized["requestId"])
            result = {
                "mode": "text_input",
                "text": None,
                "uploaded": True,
                "reason": getattr(exc, "code", type(exc).__name__),
                "error": {
                    "code": getattr(exc, "code", type(exc).__name__),
                    "status": getattr(exc, "status", None),
                },
                "fallback": dict(FALLBACK_TEXT_INPUT),
            }
            self.state["asr_last"] = copy.deepcopy(result)
            return result
        result = {
            "mode": "transcription",
            "text": text,
            "uploaded": True,
            "reason": None,
            "error": None,
            "fallback": None,
        }
        self.state["asr_last"] = copy.deepcopy(result)
        return result
