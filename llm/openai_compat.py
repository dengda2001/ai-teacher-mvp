"""OpenAI 兼容 Provider（DeepSeek / OpenAI / 其他兼容服务）。

环境变量（不绑定厂家）：
- API key：`LLM_API_KEY` → `OPENAI_API_KEY`
- base URL：`LLM_BASE_URL` → `OPENAI_BASE_URL`（必填）
- model：`LLM_MODEL` → `OPENAI_MODEL`（必填）

DeepSeek 示例：`LLM_BASE_URL=https://api.deepseek.com`、`LLM_MODEL=deepseek-chat`
OpenAI 示例：`LLM_BASE_URL=https://api.openai.com/v1`、`LLM_MODEL=gpt-4o-mini`
Endpoint：`{base_url}/chat/completions`。
"""
from __future__ import annotations

import json
import os
from typing import Any, Iterator

import httpx

from .pricing import compute_cost_rmb
from .types import LLMError, LLMRequest, LLMResponse, LLMUsage, ToolCall


def _env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    return default


class OpenAICompatibleProvider:
    """OpenAI chat/completions 格式的最小同步封装。"""

    provider_name = "openai-compatible"
    # 该 provider 支持 OpenAI function/tool calling（M1a explain 有界 tool 切片）。
    supports_tools = True
    # 支持在流式响应里累积 tool_calls（delta.tool_calls）。
    supports_stream_tools = True

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout_s: float = 60.0,
        transport: httpx.BaseTransport | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise LLMError(
                "缺少 LLM_API_KEY（或 OPENAI_API_KEY）",
                provider=self.provider_name,
            )
        if not base_url or not model:
            raise LLMError(
                "请设置 LLM_BASE_URL 和 LLM_MODEL（不默认绑定任何厂家）",
                provider=self.provider_name,
            )
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        # 最近一次流式调用的元信息；gateway 用它们写 trace/response。
        self.last_stream_finish_reason: str | None = None
        self.last_stream_usage: LLMUsage | None = None
        self.last_stream_tool_calls: list[ToolCall] = []
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(timeout_s, connect=10.0),
            transport=transport,
        )

    @classmethod
    def from_env(cls, **kwargs: Any) -> "OpenAICompatibleProvider":
        return cls(
            api_key=_env("LLM_API_KEY", "OPENAI_API_KEY"),
            base_url=_env("LLM_BASE_URL", "OPENAI_BASE_URL"),
            model=_env("LLM_MODEL", "OPENAI_MODEL"),
            **kwargs,
        )

    @property
    def _url(self) -> str:
        return f"{self.base_url}/chat/completions"

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _payload(self, request: LLMRequest, *, stream: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": request.model or self.model,
            "messages": request.messages,
            "temperature": request.temperature,
            "stream": stream,
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.response_format == "json":
            payload["response_format"] = {"type": "json_object"}
        if request.tools:
            payload["tools"] = request.tools
            if request.tool_choice is not None:
                payload["tool_choice"] = request.tool_choice
        return payload

    @staticmethod
    def _parse_tool_calls(message: dict[str, Any]) -> list[ToolCall]:
        """解析 OpenAI 兼容响应里的 message.tool_calls。"""
        raw_calls = message.get("tool_calls")
        if not isinstance(raw_calls, list):
            return []
        result: list[ToolCall] = []
        for index, raw in enumerate(raw_calls):
            if not isinstance(raw, dict):
                continue
            function = raw.get("function")
            if not isinstance(function, dict):
                continue
            name = function.get("name")
            if not isinstance(name, str) or not name.strip():
                continue
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                args_text = arguments
            elif arguments is None:
                args_text = "{}"
            else:
                args_text = json.dumps(arguments, ensure_ascii=False)
            call_id = raw.get("id")
            if not isinstance(call_id, str) or not call_id.strip():
                call_id = f"call_{index}"
            result.append(
                ToolCall(
                    id=call_id,
                    name=name.strip(),
                    arguments=args_text,
                )
            )
        return result

    def _raise_for_status(self, response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        try:
            body = response.text[:500]
        except Exception:
            body = ""
        retryable = response.status_code == 429 or response.status_code >= 500
        raise LLMError(
            f"LLM HTTP {response.status_code}: {body}",
            status_code=response.status_code,
            retryable=retryable,
            provider=self.provider_name,
        )

    @staticmethod
    def _usage(data: dict[str, Any], model: str | None = None) -> LLMUsage:
        usage = data.get("usage") or {}

        def _int(value: Any) -> int:
            try:
                return max(0, int(value or 0))
            except (TypeError, ValueError):
                return 0

        prompt_tokens = _int(usage.get("prompt_tokens"))
        completion_tokens = _int(usage.get("completion_tokens"))
        total_tokens = _int(usage.get("total_tokens"))
        hit_raw = usage.get("prompt_cache_hit_tokens")
        miss_raw = usage.get("prompt_cache_miss_tokens")
        if hit_raw is None and miss_raw is None:
            details = usage.get("prompt_tokens_details")
            if isinstance(details, dict) and details.get("cached_tokens") is not None:
                hit_raw = details.get("cached_tokens")
        hit: int | None = _int(hit_raw) if hit_raw is not None else None
        miss: int | None = _int(miss_raw) if miss_raw is not None else None
        if hit is None and miss is None:
            cache_hit_tokens, cache_miss_tokens = 0, prompt_tokens
        elif hit is None:
            assert miss is not None
            cache_miss_tokens = min(miss, prompt_tokens)
            cache_hit_tokens = prompt_tokens - cache_miss_tokens
        elif miss is None:
            cache_hit_tokens = min(hit, prompt_tokens)
            cache_miss_tokens = prompt_tokens - cache_hit_tokens
        else:
            cache_hit_tokens, cache_miss_tokens = hit, miss
        cost_model = model or str(data.get("model") or "")
        cost_rmb = compute_cost_rmb(
            cost_model,
            prompt_tokens,
            completion_tokens,
            cache_hit_tokens=cache_hit_tokens,
            cache_miss_tokens=cache_miss_tokens,
        )
        return LLMUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost_rmb=cost_rmb,
            cache_hit_tokens=cache_hit_tokens,
            cache_miss_tokens=cache_miss_tokens,
        )

    def complete(self, request: LLMRequest) -> LLMResponse:
        try:
            response = self._client.post(
                self._url,
                headers=self._headers,
                json=self._payload(request, stream=False),
            )
        except httpx.HTTPError as exc:
            raise LLMError(
                f"LLM 网络错误：{exc}",
                retryable=True,
                provider=self.provider_name,
            ) from exc

        self._raise_for_status(response)
        try:
            data = response.json()
            choice = data["choices"][0]
            message = choice.get("message") or {}
            text = message.get("content") or ""
            finish_reason = choice.get("finish_reason")
            tool_calls = self._parse_tool_calls(message)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError(
                f"LLM 响应格式错误：{response.text[:300]}",
                retryable=True,
                provider=self.provider_name,
            ) from exc

        if not text and not tool_calls and finish_reason == "length":
            raise LLMError(
                "LLM 输出为空且 finish_reason=length：max_tokens 可能被 reasoning 占满，"
                "请提高 max_tokens 或改用非推理模型",
                retryable=False,
                provider=self.provider_name,
            )

        response_model = str(data.get("model") or request.model or self.model)
        return LLMResponse(
            text=text,
            model=response_model,
            usage=self._usage(data, model=response_model),
            finish_reason=choice.get("finish_reason"),
            raw=data,
            tool_calls=tool_calls,
        )

    def stream(self, request: LLMRequest) -> Iterator[str]:
        saw_done = False
        saw_text = False
        finish_reason: str | None = None
        usage_payload: dict[str, Any] | None = None
        stream_model: str | None = None
        tool_call_slots: dict[int, dict[str, str]] = {}
        self.last_stream_finish_reason = None
        self.last_stream_usage = None
        self.last_stream_tool_calls = []
        try:
            with self._client.stream(
                "POST",
                self._url,
                headers=self._headers,
                json=self._payload(request, stream=True),
            ) as response:
                self._raise_for_status(response)
                for line in response.iter_lines():
                    line = line.strip()
                    if not line or not line.startswith("data:"):
                        continue
                    data_text = line[len("data:") :].strip()
                    if data_text == "[DONE]":
                        saw_done = True
                        break
                    try:
                        data = json.loads(data_text)
                    except ValueError:
                        continue
                    if data.get("error"):
                        raise LLMError(
                            f"LLM stream error：{data['error']}",
                            retryable=True,
                            provider=self.provider_name,
                        )
                    if data.get("model"):
                        stream_model = str(data["model"])
                    if data.get("usage"):
                        usage_payload = data
                    try:
                        choice = data["choices"][0]
                        finish_reason = choice.get("finish_reason") or finish_reason
                        delta = choice.get("delta") or {}
                        text = delta.get("content") or ""
                        raw_tool_calls = delta.get("tool_calls")
                        if isinstance(raw_tool_calls, list):
                            for raw_call in raw_tool_calls:
                                if not isinstance(raw_call, dict):
                                    continue
                                try:
                                    slot_index = int(raw_call.get("index") or 0)
                                except (TypeError, ValueError):
                                    slot_index = 0
                                slot = tool_call_slots.setdefault(
                                    slot_index,
                                    {"id": "", "name": "", "arguments": ""},
                                )
                                raw_id = raw_call.get("id")
                                if isinstance(raw_id, str) and raw_id:
                                    slot["id"] = raw_id
                                function = raw_call.get("function")
                                if isinstance(function, dict):
                                    raw_name = function.get("name")
                                    if isinstance(raw_name, str) and raw_name:
                                        slot["name"] += raw_name
                                    raw_arguments = function.get("arguments")
                                    if isinstance(raw_arguments, str):
                                        slot["arguments"] += raw_arguments
                    except (KeyError, IndexError, TypeError):
                        continue
                    if text:
                        saw_text = True
                        yield text
        except httpx.HTTPError as exc:
            raise LLMError(
                f"LLM 流式网络错误：{exc}",
                retryable=True,
                provider=self.provider_name,
            ) from exc
        usage: LLMUsage | None = None
        if usage_payload is not None:
            usage = self._usage(
                usage_payload,
                model=stream_model or request.model or self.model,
            )
        self.last_stream_finish_reason = finish_reason
        self.last_stream_usage = usage
        self.last_stream_tool_calls = [
            ToolCall(
                id=slot["id"] or f"call_{idx}",
                name=slot["name"].strip(),
                arguments=slot["arguments"] or "{}",
            )
            for idx, slot in sorted(tool_call_slots.items())
            if slot["name"].strip()
        ]
        if not saw_done and finish_reason not in ("stop", "length", "tool_calls"):
            raise LLMError(
                "LLM 流式响应提前结束",
                retryable=True,
                provider=self.provider_name,
            )
        if not saw_text and finish_reason == "length":
            raise LLMError(
                "LLM 流式输出为空且 finish_reason=length：max_tokens 可能被 reasoning 占满，"
                "请提高 max_tokens 或改用非推理模型",
                retryable=False,
                provider=self.provider_name,
            )
