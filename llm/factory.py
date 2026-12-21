"""LLM 组件装配：OpenAI 兼容 provider + Gateway + Teacher/Grader/Planner。"""
from __future__ import annotations

from dataclasses import dataclass

from .gateway import LLMGateway, TraceSink, resolve_max_cost_rmb
from .grader import LLMGrader
from .openai_compat import OpenAICompatibleProvider
from .planner import LLMPlanner
from .teacher import LLMTeacher
from .types import LLMProvider
from typing import Any


@dataclass(frozen=True)
class LLMComponents:
    gateway: LLMGateway
    teacher: LLMTeacher
    grader: LLMGrader
    planner: LLMPlanner
    provider: LLMProvider


def build_llm_components(
    provider: LLMProvider | None = None,
    *,
    fallback_provider: LLMProvider | None = None,
    max_retries: int = 1,
    retry_delay_s: float = 0.2,
    trace_sink: TraceSink | None = None,
    max_cost_rmb: float | None = None,
    explain_tools: bool | None = None,
    tool_context: Any = None,
) -> LLMComponents:
    """默认用环境变量装配 OpenAI 兼容 provider；测试可注入 fake provider。

    `max_cost_rmb` 未显式传入时读取 `LLM_MAX_COST_RMB`（人民币累计成本上限）。
    `explain_tools` 未显式传入时读取 `LLM_EXPLAIN_TOOLS`（默认开启；provider
    不支持 tool calling 时自动退回普通流式讲解）。
    """
    if provider is None:
        provider = OpenAICompatibleProvider.from_env()
    gateway = LLMGateway(
        provider,
        fallback_provider=fallback_provider,
        max_retries=max_retries,
        retry_delay_s=retry_delay_s,
        trace_sink=trace_sink,
        max_cost_rmb=resolve_max_cost_rmb(max_cost_rmb),
    )
    return LLMComponents(
        gateway=gateway,
        teacher=LLMTeacher(
            gateway,
            explain_tools=explain_tools,
            tool_context=tool_context,
        ),
        grader=LLMGrader(gateway),
        planner=LLMPlanner(gateway),
        provider=provider,
    )
