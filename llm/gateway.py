"""LLM Gateway：Observe（trace/token）→ Reliability（重试/降级）→ Provider。

只做薄的一层，不引入 middleware registry。节点/Teacher 只依赖 gateway，
不直接碰 HTTP 和 provider。
"""
from __future__ import annotations

import json
import math
import os
import time
from typing import Any, Callable, Mapping

from .types import LLMError, LLMProvider, LLMRequest, LLMResponse, LLMUsage


TraceSink = Callable[[dict[str, Any]], None]


def _provider_name(provider: LLMProvider) -> str:
    return str(getattr(provider, "provider_name", type(provider).__name__))


def _coerce_max_cost_rmb(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            number = float(raw)
        except ValueError:
            return None
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
    else:
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return number


def resolve_max_cost_rmb(
    explicit: float | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> float | None:
    """解析人民币成本上限：显式参数优先，否则读 `LLM_MAX_COST_RMB`。"""
    if explicit is not None:
        return _coerce_max_cost_rmb(explicit)
    environ = os.environ if env is None else env
    return _coerce_max_cost_rmb(environ.get("LLM_MAX_COST_RMB"))


class LLMGateway:
    def __init__(
        self,
        provider: LLMProvider,
        *,
        fallback_provider: LLMProvider | None = None,
        max_retries: int = 1,
        retry_delay_s: float = 0.2,
        trace_sink: TraceSink | None = None,
        max_cost_rmb: float | None = None,
    ) -> None:
        self.provider = provider
        self.fallback_provider = fallback_provider
        self.max_retries = max(0, max_retries)
        self.retry_delay_s = max(0.0, retry_delay_s)
        self.trace_sink = trace_sink
        self.max_cost_rmb = resolve_max_cost_rmb(max_cost_rmb)
        self._spent_cost_rmb = 0.0
        self._last_provider_name: str | None = None

    @property
    def spent_cost_rmb(self) -> float:
        return round(self._spent_cost_rmb, 12)

    @property
    def remaining_cost_rmb(self) -> float | None:
        if self.max_cost_rmb is None:
            return None
        return round(max(0.0, self.max_cost_rmb - self._spent_cost_rmb), 12)

    def _trace(self, event: dict[str, Any]) -> None:
        if self.trace_sink is not None:
            self.trace_sink(event)

    def emit_trace(self, event: dict[str, Any]) -> None:
        """给 Teacher/agent 写工具相关 trace 事件（sink 异常不影响调用）。"""
        if self.trace_sink is None:
            return
        try:
            self.trace_sink(event)
        except Exception:
            pass

    def _record_cost(self, usage: LLMUsage | None) -> None:
        if usage is None:
            return
        cost = usage.cost_rmb
        if (
            isinstance(cost, (int, float))
            and not isinstance(cost, bool)
            and math.isfinite(float(cost))
            and cost > 0
        ):
            self._spent_cost_rmb += float(cost)

    def _check_cost_cap(
        self,
        request: LLMRequest,
        provider: LLMProvider,
        mode: str,
    ) -> None:
        if self.max_cost_rmb is None:
            return
        if self._spent_cost_rmb < self.max_cost_rmb:
            return
        provider_name = _provider_name(provider)
        self._trace(
            {
                "type": "cost_cap_exceeded",
                "mode": mode,
                "provider": provider_name,
                "model": request.model or getattr(provider, "model", None),
                "trace_id": request.metadata.get("trace_id"),
                "purpose": request.metadata.get("purpose"),
                "prompt_hash": request.metadata.get("prompt_hash"),
                "spent_rmb": round(self._spent_cost_rmb, 12),
                "cap_rmb": self.max_cost_rmb,
            }
        )
        raise LLMError(
            "LLM cost cap exceeded",
            retryable=False,
            provider=provider_name,
        )

    def _providers(self) -> list[tuple[LLMProvider, bool]]:
        result: list[tuple[LLMProvider, bool]] = [(self.provider, False)]
        if self.fallback_provider is not None:
            result.append((self.fallback_provider, True))
        return result

    def complete(self, request: LLMRequest) -> LLMResponse:
        last_error: LLMError | None = None
        for provider, is_fallback in self._providers():
            for attempt in range(self.max_retries + 1):
                self._check_cost_cap(request, provider, "complete")
                started = time.perf_counter()
                try:
                    response = provider.complete(request)
                except Exception as exc:
                    if isinstance(exc, LLMError):
                        last_error = exc
                        retryable = exc.retryable
                        status_code = exc.status_code
                    else:
                        last_error = LLMError(
                            f"provider 异常：{exc}",
                            retryable=False,
                        )
                        retryable = False
                        status_code = None
                    self._trace(
                        {
                            "type": "llm_call",
                            "mode": "complete",
                            "provider": _provider_name(provider),
                            "model": request.model,
                            "trace_id": request.metadata.get("trace_id"),
                            "purpose": request.metadata.get("purpose"),
                            "prompt_hash": request.metadata.get("prompt_hash"),
                            "latency_ms": int((time.perf_counter() - started) * 1000),
                            "fallback": is_fallback,
                            "error": str(exc),
                            "retryable": retryable,
                            "status_code": status_code,
                        }
                    )
                    if retryable and attempt < self.max_retries:
                        time.sleep(self.retry_delay_s)
                        continue
                    break
                complete_event = {
                    "type": "llm_call",
                    "mode": "complete",
                    "provider": _provider_name(provider),
                    "model": response.model,
                    "trace_id": request.metadata.get("trace_id"),
                    "purpose": request.metadata.get("purpose"),
                    "prompt_hash": request.metadata.get("prompt_hash"),
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "prompt_tokens": response.usage.prompt_tokens,
                    "completion_tokens": response.usage.completion_tokens,
                    "total_tokens": response.usage.total_tokens,
                    "cache_hit_tokens": response.usage.cache_hit_tokens,
                    "cache_miss_tokens": response.usage.cache_miss_tokens,
                    "cost_rmb": response.usage.cost_rmb,
                    "finish_reason": response.finish_reason,
                    "fallback": is_fallback,
                }
                tool_calls = getattr(response, "tool_calls", None) or []
                if tool_calls:
                    complete_event["tool_calls"] = [
                        getattr(call, "name", str(call)) for call in tool_calls
                    ]
                self._trace(complete_event)
                self._record_cost(response.usage)
                self._last_provider_name = _provider_name(provider)
                return response
        raise last_error or LLMError("LLM 调用失败", retryable=False)

    def stream(
        self,
        request: LLMRequest,
        on_chunk: Callable[[str], None],
    ) -> LLMResponse:
        """流式调用；只在还没收到任何 chunk 时重试/降级。"""
        last_error: LLMError | None = None
        for provider, is_fallback in self._providers():
            for attempt in range(self.max_retries + 1):
                self._check_cost_cap(request, provider, "stream")
                started = time.perf_counter()
                chunks: list[str] = []
                try:
                    for chunk in provider.stream(request):
                        if not chunk:
                            continue
                        chunks.append(chunk)
                        on_chunk(chunk)
                except Exception as exc:
                    if isinstance(exc, LLMError):
                        last_error = exc
                        retryable = exc.retryable
                    else:
                        last_error = LLMError(f"provider 异常：{exc}", retryable=False)
                        retryable = False
                    partial_usage = getattr(provider, "last_stream_usage", None)
                    if not isinstance(partial_usage, LLMUsage):
                        partial_usage = None
                    self._record_cost(partial_usage)
                    self._trace(
                        {
                            "type": "llm_call",
                            "mode": "stream",
                            "provider": _provider_name(provider),
                            "model": request.model or getattr(provider, "model", ""),
                            "trace_id": request.metadata.get("trace_id"),
                            "purpose": request.metadata.get("purpose"),
                            "prompt_hash": request.metadata.get("prompt_hash"),
                            "latency_ms": int((time.perf_counter() - started) * 1000),
                            "fallback": is_fallback,
                            "error": str(exc),
                            "retryable": retryable,
                        }
                    )
                    # 已经吐过 token 不能再重试/降级，否则前端会收到重复文本。
                    if chunks:
                        return LLMResponse(
                            text="".join(chunks),
                            model=request.model or getattr(provider, "model", ""),
                            usage=partial_usage or LLMUsage(),
                            finish_reason="stream_error",
                        )
                    if not retryable or attempt >= self.max_retries:
                        break
                    time.sleep(self.retry_delay_s)
                    continue

                text = "".join(chunks)
                finish_reason = getattr(provider, "last_stream_finish_reason", None)
                usage = getattr(provider, "last_stream_usage", None)
                if not isinstance(usage, LLMUsage):
                    usage = None
                self._record_cost(usage)
                self._last_provider_name = _provider_name(provider)
                stream_tool_calls = list(
                    getattr(provider, "last_stream_tool_calls", None) or []
                )
                stream_event = {
                    "type": "llm_call",
                    "mode": "stream",
                    "provider": _provider_name(provider),
                    "model": request.model or getattr(provider, "model", ""),
                    "trace_id": request.metadata.get("trace_id"),
                    "purpose": request.metadata.get("purpose"),
                    "prompt_hash": request.metadata.get("prompt_hash"),
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "finish_reason": finish_reason,
                    "prompt_tokens": usage.prompt_tokens if usage else 0,
                    "completion_tokens": usage.completion_tokens if usage else 0,
                    "total_tokens": usage.total_tokens if usage else 0,
                    "cache_hit_tokens": usage.cache_hit_tokens if usage else 0,
                    "cache_miss_tokens": usage.cache_miss_tokens if usage else 0,
                    "cost_rmb": usage.cost_rmb if usage else None,
                    "fallback": is_fallback,
                }
                if stream_tool_calls:
                    stream_event["tool_calls"] = [
                        getattr(call, "name", str(call)) for call in stream_tool_calls
                    ]
                self._trace(stream_event)
                return LLMResponse(
                    text=text,
                    model=request.model or getattr(provider, "model", ""),
                    usage=usage or LLMUsage(),
                    finish_reason=finish_reason,
                    tool_calls=stream_tool_calls,
                )
        raise last_error or LLMError("LLM 流式调用失败", retryable=False)

    def _trace_parse_error(
        self,
        request: LLMRequest,
        response: LLMResponse,
        error: str,
    ) -> None:
        self._trace(
            {
                "type": "llm_parse_error",
                "mode": "complete",
                "provider": self._last_provider_name or _provider_name(self.provider),
                "model": (
                    response.model
                    or request.model
                    or getattr(self.provider, "model", None)
                ),
                "trace_id": request.metadata.get("trace_id"),
                "purpose": request.metadata.get("purpose"),
                "prompt_hash": request.metadata.get("prompt_hash"),
                "error": error,
                "retryable": False,
            }
        )

    def complete_json(self, request: LLMRequest) -> tuple[dict[str, Any], LLMResponse]:
        """请求 JSON 输出并解析；解析失败抛 LLMError（由调用方 fallback）。"""
        json_request = LLMRequest(
            messages=request.messages,
            model=request.model,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            response_format="json",
            metadata=request.metadata,
        )
        response = self.complete(json_request)
        text = response.text.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()
        provider_name = self._last_provider_name or _provider_name(self.provider)
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            message = f"LLM JSON 解析失败：{text[:200]}"
            self._trace_parse_error(request, response, message)
            raise LLMError(
                message,
                retryable=False,
                provider=provider_name,
            ) from exc
        if not isinstance(data, dict):
            message = "LLM JSON 输出不是 object"
            self._trace_parse_error(request, response, message)
            raise LLMError(message, retryable=False, provider=provider_name)
        return data, response
