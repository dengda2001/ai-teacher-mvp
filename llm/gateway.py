"""LLM Gateway：Observe（trace/token）→ Reliability（重试/降级）→ Provider。

只做薄的一层，不引入 middleware registry。节点/Teacher 只依赖 gateway，
不直接碰 HTTP 和 provider。
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable

from .types import LLMError, LLMProvider, LLMRequest, LLMResponse, LLMUsage


TraceSink = Callable[[dict[str, Any]], None]


class LLMGateway:
    def __init__(
        self,
        provider: LLMProvider,
        *,
        fallback_provider: LLMProvider | None = None,
        max_retries: int = 1,
        retry_delay_s: float = 0.2,
        trace_sink: TraceSink | None = None,
    ) -> None:
        self.provider = provider
        self.fallback_provider = fallback_provider
        self.max_retries = max(0, max_retries)
        self.retry_delay_s = max(0.0, retry_delay_s)
        self.trace_sink = trace_sink

    def _trace(self, event: dict[str, Any]) -> None:
        if self.trace_sink is not None:
            self.trace_sink(event)

    def _providers(self) -> list[tuple[LLMProvider, bool]]:
        result: list[tuple[LLMProvider, bool]] = [(self.provider, False)]
        if self.fallback_provider is not None:
            result.append((self.fallback_provider, True))
        return result

    def complete(self, request: LLMRequest) -> LLMResponse:
        last_error: LLMError | None = None
        for provider, is_fallback in self._providers():
            for attempt in range(self.max_retries + 1):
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
                            "provider": getattr(provider, "provider_name", type(provider).__name__),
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
                self._trace(
                    {
                        "type": "llm_call",
                        "mode": "complete",
                        "provider": getattr(provider, "provider_name", type(provider).__name__),
                        "model": response.model,
                        "trace_id": request.metadata.get("trace_id"),
                        "purpose": request.metadata.get("purpose"),
                        "prompt_hash": request.metadata.get("prompt_hash"),
                        "latency_ms": int((time.perf_counter() - started) * 1000),
                        "prompt_tokens": response.usage.prompt_tokens,
                        "completion_tokens": response.usage.completion_tokens,
                        "total_tokens": response.usage.total_tokens,
                        "cost_usd": response.usage.cost_usd,
                        "finish_reason": response.finish_reason,
                        "fallback": is_fallback,
                    }
                )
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
                    self._trace(
                        {
                            "type": "llm_call",
                            "mode": "stream",
                            "provider": getattr(provider, "provider_name", type(provider).__name__),
                            "model": request.model,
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
                            finish_reason="stream_error",
                        )
                    if not retryable or attempt >= self.max_retries:
                        break
                    time.sleep(self.retry_delay_s)
                    continue

                text = "".join(chunks)
                finish_reason = getattr(provider, "last_stream_finish_reason", None)
                usage = getattr(provider, "last_stream_usage", None)
                self._trace(
                    {
                        "type": "llm_call",
                        "mode": "stream",
                        "provider": getattr(provider, "provider_name", type(provider).__name__),
                        "model": request.model or getattr(provider, "model", ""),
                        "trace_id": request.metadata.get("trace_id"),
                        "purpose": request.metadata.get("purpose"),
                        "prompt_hash": request.metadata.get("prompt_hash"),
                        "latency_ms": int((time.perf_counter() - started) * 1000),
                        "finish_reason": finish_reason,
                        "prompt_tokens": getattr(usage, "prompt_tokens", 0) if usage else 0,
                        "completion_tokens": getattr(usage, "completion_tokens", 0) if usage else 0,
                        "total_tokens": getattr(usage, "total_tokens", 0) if usage else 0,
                        "fallback": is_fallback,
                    }
                )
                return LLMResponse(
                    text=text,
                    model=request.model or getattr(provider, "model", ""),
                    usage=usage or LLMUsage(),
                    finish_reason=finish_reason,
                )
        raise last_error or LLMError("LLM 流式调用失败", retryable=False)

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
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError(
                f"LLM JSON 解析失败：{text[:200]}",
                retryable=False,
            ) from exc
        if not isinstance(data, dict):
            raise LLMError("LLM JSON 输出不是 object", retryable=False)
        return data, response
