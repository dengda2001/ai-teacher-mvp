"""组件选择：真实 LLM 组件（LLMTeacher/Grader/Planner）或显式 Dev 兜底。

模式（AIT_COMPONENTS / create_app(components=...) / api.server --components）：
- auto（默认）：LLM 配置完整则装配真实组件；否则/装配失败回退 Dev 并告警。
- llm：必须装配真实组件；配置缺失或装配失败直接抛 ComponentConfigError。
- dev：强制使用 Dev 组件（AIT_DEV_COMPONENTS=1 等价于 dev）。
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .config import (
    ComponentConfigError,
    component_mode,
    llm_config_status,
    llm_model_name,
    redact_secrets,
)

logger = logging.getLogger("ait.components")


@dataclass(frozen=True)
class ComponentSelection:
    requested: str  # auto | llm | dev
    selected: str   # llm | dev
    reason: str


@dataclass(frozen=True)
class ResolvedComponents:
    teacher: Any
    grader: Any
    planner: Any
    selection: ComponentSelection
    llm: Any | None = None


def _dev_components() -> tuple[Any, Any, Any]:
    from .dev_components import DevGrader, DevPlanner, DevTeacher

    return DevTeacher(), DevGrader(), DevPlanner()


def _default_build_llm(*, trace_sink: Callable[[dict[str, Any]], None] | None = None) -> Any:
    from llm import build_llm_components

    return build_llm_components(trace_sink=trace_sink)


def resolve_default_components(
    *,
    mode: str | None = None,
    trace_sink: Callable[[dict[str, Any]], None] | None = None,
    env: Mapping[str, str] | None = None,
    build_llm: Callable[..., Any] | None = None,
) -> ResolvedComponents:
    """按模式解析默认组件；若使用真实 LLM，构建时注入 trace_sink。"""
    environ = os.environ if env is None else env
    requested = component_mode(override=mode, env=environ)

    if requested == "dev":
        teacher, grader, planner = _dev_components()
        reason = "AIT_COMPONENTS=dev"
        logger.info("AIT 组件：dev（显式指定）")
        return ResolvedComponents(
            teacher, grader, planner,
            ComponentSelection(requested=requested, selected="dev", reason=reason),
        )

    ready, missing = llm_config_status(environ)
    if not ready:
        missing_text = ", ".join(missing)
        if requested == "llm":
            raise ComponentConfigError(
                f"AIT_COMPONENTS=llm 要求完整的 LLM 配置，缺少：{missing_text}"
            )
        teacher, grader, planner = _dev_components()
        warning = f"LLM 配置不完整（缺少 {missing_text}），回退到 dev 组件"
        logger.warning("AIT 组件：%s。", warning)
        return ResolvedComponents(
            teacher, grader, planner,
            ComponentSelection(requested=requested, selected="dev", reason=warning),
        )

    builder = build_llm or _default_build_llm
    builder_name = getattr(builder, "__name__", type(builder).__name__)
    try:
        components = builder(trace_sink=trace_sink)
        teacher = getattr(components, "teacher", None)
        grader = getattr(components, "grader", None)
        planner = getattr(components, "planner", None)
        if teacher is None or grader is None or planner is None:
            raise ComponentConfigError("build_llm_components 返回对象缺少 teacher/grader/planner")
    except Exception as exc:
        raw_message = redact_secrets(f"{type(exc).__name__}: {exc}", environ)
        if requested == "llm":
            raise ComponentConfigError(
                f"AIT_COMPONENTS=llm 构建真实 LLM 组件失败：{raw_message}"
            ) from exc
        teacher, grader, planner = _dev_components()
        warning = f"构建真实 LLM 组件失败（{raw_message}），回退到 dev 组件"
        logger.warning("AIT 组件：%s。", warning)
        return ResolvedComponents(
            teacher, grader, planner,
            ComponentSelection(requested=requested, selected="dev", reason=warning),
        )

    provider_obj = getattr(components, "provider", None)
    model = llm_model_name(environ) or getattr(provider_obj, "model", None)
    provider = (
        getattr(provider_obj, "provider_name", type(provider_obj).__name__)
        if provider_obj is not None
        else "unknown"
    )
    if trace_sink is not None:
        try:
            trace_sink(
                {
                    "type": "components",
                    "selected": "llm",
                    "mode": requested,
                    "provider": provider,
                    "model": model,
                }
            )
        except Exception:
            logger.warning("写入组件选择 trace 事件失败（已忽略）。")
    reason = f"built via {builder_name}"
    logger.info(
        "AIT 组件：使用真实 LLM 组件（mode=%s，provider=%s，model=%s）。",
        requested,
        provider,
        model,
    )
    return ResolvedComponents(
        teacher, grader, planner,
        ComponentSelection(requested=requested, selected="llm", reason=reason),
        llm=components,
    )
