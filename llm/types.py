"""LLM 边界的通用类型：请求、响应、用量、错误。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator, Protocol


@dataclass(frozen=True)
class ToolCall:
    """模型发起的一次 tool call（OpenAI chat/completions 格式）。"""

    id: str                             # tool_call_id；回填 role=tool 消息时使用
    name: str                           # 工具名（如 lookup_formula）
    arguments: str = "{}"               # JSON 字符串；由调用方解析/校验


@dataclass(frozen=True)
class LLMRequest:
    """一次模型调用。"""

    messages: list[dict[str, Any]]       # [{"role":"system"/"user"/"assistant","content":...}]
    model: str | None = None             # None=provider 默认模型
    temperature: float = 0.3
    max_tokens: int | None = None
    response_format: str | None = None   # None 或 "json"
    metadata: dict[str, Any] = field(default_factory=dict)  # trace/purpose 等
    tools: list[dict[str, Any]] | None = None   # OpenAI tools 定义；None=不带工具
    tool_choice: str | dict[str, Any] | None = None  # "auto" / "none" / ...


@dataclass(frozen=True)
class LLMUsage:
    """token 用量；cost_rmb 按 provider 人民币（RMB/CNY）价格计算，未知为 None。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_rmb: float | None = None
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0


@dataclass(frozen=True)
class LLMResponse:
    """模型最终响应。"""

    text: str
    model: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    finish_reason: str | None = None
    raw: dict[str, Any] | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)  # 空列表=没有工具调用


class LLMError(Exception):
    """所有 LLM 调用错误的统一异常。"""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        provider: str = "",
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable
        self.provider = provider


class LLMProvider(Protocol):
    """Provider 接口：DeepSeek / 其他厂家 / 测试 fake。"""

    def complete(self, request: LLMRequest) -> LLMResponse:
        """非流式调用。"""

    def stream(self, request: LLMRequest) -> Iterator[str]:
        """流式调用：逐段 yield 文本。"""
