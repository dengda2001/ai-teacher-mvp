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

from .types import LLMError, LLMRequest, LLMResponse, LLMUsage


def _env(*names: str, default: str = "") -> str:
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    return default


class OpenAICompatibleProvider:
    """OpenAI chat/completions 格式的最小同步封装。"""

    provider_name = "openai-compatible"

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
        return payload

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
    def _usage(data: dict[str, Any]) -> LLMUsage:
        usage = data.get("usage") or {}
        return LLMUsage(
            prompt_tokens=int(usage.get("prompt_tokens") or 0),
            completion_tokens=int(usage.get("completion_tokens") or 0),
            total_tokens=int(usage.get("total_tokens") or 0),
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
            text = choice["message"].get("content") or ""
            finish_reason = choice.get("finish_reason")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError(
                f"LLM 响应格式错误：{response.text[:300]}",
                retryable=True,
                provider=self.provider_name,
            ) from exc

        if not text and finish_reason == "length":
            raise LLMError(
                "LLM 输出为空且 finish_reason=length：max_tokens 可能被 reasoning 占满，"
                "请提高 max_tokens 或改用非推理模型",
                retryable=False,
                provider=self.provider_name,
            )

        return LLMResponse(
            text=text,
            model=str(data.get("model") or request.model or self.model),
            usage=self._usage(data),
            finish_reason=choice.get("finish_reason"),
            raw=data,
        )

    def stream(self, request: LLMRequest) -> Iterator[str]:
        saw_done = False
        saw_text = False
        finish_reason: str | None = None
        usage: LLMUsage | None = None
        self.last_stream_finish_reason = None
        self.last_stream_usage = None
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
                    if data.get("usage"):
                        usage = self._usage(data)
                    try:
                        choice = data["choices"][0]
                        finish_reason = choice.get("finish_reason") or finish_reason
                        delta = choice.get("delta") or {}
                        text = delta.get("content") or ""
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
        self.last_stream_finish_reason = finish_reason
        self.last_stream_usage = usage
        if not saw_done and finish_reason not in ("stop", "length"):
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
