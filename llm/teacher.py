"""基于 LLMGateway 的 Teacher 实现（OpenAI 兼容 provider 通用）。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from typing import Any, Callable, Mapping

from runtime.teaching.contracts import Explanation, GradeResult
from runtime.teaching.hints import parse_solution_steps, public_fields_from_spec
from runtime.teaching.prompts import (
    compose_explain_prompt,
    load_followup_prompts,
    load_hint_prompts,
    read_prompt,
)
from tools import (
    DEFAULT_ALLOWLIST,
    DEFAULT_MAX_RESULTS,
    ToolContext,
    execute_tool,
    openai_tool_definitions,
)

from .explain_agent import (
    MAX_EXPLAIN_STEPS,
    MAX_TOOL_CALLS,
    check_grounding,
    collect_allowed_formulas,
    deterministic_fallback_explanation,
)
from .gateway import LLMGateway
from .types import LLMRequest


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off", "disabled")


def _subject_code(material: dict[str, Any]) -> str | None:
    subject = material.get("subject") or {}
    if isinstance(subject, dict):
        return subject.get("code")
    return None


def _context_payload(
    kp: dict[str, Any],
    material: dict[str, Any],
    state: dict[str, Any],
) -> dict[str, Any]:
    memory = state.get("memory_pack") or {}
    entries = memory.get("entries") if isinstance(memory, dict) else []
    return {
        "kp": kp,
        "segment": material.get("segment"),
        "blocks": material.get("blocks", []),
        "equations": material.get("equations", []),
        "visuals": material.get("visuals", []),
        "memory": entries or [],
        "review_items": state.get("review_items", []),
        "review_timeout": bool(state.get("review_timeout")),
        "weak_kps": material.get("weak_kps", []),
    }


def _prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:12]


class LLMTeacher:
    """实现 Teacher 协议；prompt 全部来自 prompts/。"""

    def __init__(
        self,
        gateway: LLMGateway,
        *,
        explain_max_tokens: int | None = None,
        feedback_max_tokens: int | None = None,
        hint_max_tokens: int | None = None,
        followup_max_tokens: int | None = None,
        explain_tools: bool | None = None,
        tool_context: Any = None,
        tool_timeout_s: float = 1.0,
        tool_registry: Mapping[str, Callable[[dict[str, Any], ToolContext], Any]] | None = None,
        tool_allowlist: frozenset[str] | set[str] | None = None,
    ) -> None:
        self.gateway = gateway
        if explain_tools is None:
            explain_tools = _parse_bool_env("LLM_EXPLAIN_TOOLS", True)
        self.explain_tools = bool(explain_tools)
        self.tool_context = tool_context
        try:
            timeout_s = float(tool_timeout_s)
        except (TypeError, ValueError):
            timeout_s = 1.0
        self.tool_timeout_s = timeout_s if timeout_s >= 0 else 1.0
        self.tool_registry = tool_registry
        self.tool_allowlist = frozenset(
            tool_allowlist if tool_allowlist is not None else DEFAULT_ALLOWLIST
        )
        self.last_tool_summary: dict[str, Any] | None = None
        if explain_max_tokens is None:
            raw = os.environ.get("LLM_EXPLAIN_MAX_TOKENS", "").strip()
            try:
                explain_max_tokens = int(raw) if raw else 4096
            except ValueError:
                explain_max_tokens = 4096
        self.explain_max_tokens = max(256, int(explain_max_tokens))
        if feedback_max_tokens is None:
            raw = os.environ.get("LLM_FEEDBACK_MAX_TOKENS", "").strip()
            try:
                feedback_max_tokens = int(raw) if raw else 1024
            except ValueError:
                feedback_max_tokens = 1024
        self.feedback_max_tokens = max(256, int(feedback_max_tokens))
        if hint_max_tokens is None:
            raw = os.environ.get("LLM_HINT_MAX_TOKENS", "").strip()
            try:
                hint_max_tokens = int(raw) if raw else 256
            except ValueError:
                hint_max_tokens = 256
        self.hint_max_tokens = max(128, int(hint_max_tokens))
        if followup_max_tokens is None:
            raw = os.environ.get("LLM_FOLLOWUP_MAX_TOKENS", "").strip()
            try:
                followup_max_tokens = int(raw) if raw else 1024
            except ValueError:
                followup_max_tokens = 1024
        self.followup_max_tokens = max(256, int(followup_max_tokens))

    def _messages(
        self,
        system_prompt: str,
        payload: dict[str, Any],
        task: str,
    ) -> list[dict[str, str]]:
        return [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            {"role": "user", "content": task},
        ]

    def explain(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
    ) -> Explanation:
        system = compose_explain_prompt(
            _subject_code(material),
            strategy,
            review_timeout=bool(state.get("review_timeout")),
        )
        request = LLMRequest(
            messages=self._messages(
                system,
                _context_payload(kp, material, state),
                "请按当前 strategy 讲解这一段的当前 KP；不要提前给出练习答案。",
            ),
            metadata={
                "purpose": "explain",
                "trace_id": state.get("trace_id"),
                "prompt_hash": _prompt_hash(system),
                "kp_id": material.get("kp", {}).get("id") if isinstance(material.get("kp"), dict) else None,
                "strategy": strategy,
            },
            max_tokens=self.explain_max_tokens,
        )
        response = self.gateway.complete(request)
        return Explanation(text=response.text, strategy=strategy)

    def _provider_supports_tools(self) -> bool:
        provider = self.gateway.provider
        return bool(getattr(provider, "supports_tools", False)) and callable(
            getattr(provider, "complete", None)
        )

    def _tool_ctx(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
    ) -> ToolContext:
        base = self.tool_context

        def base_get(key: str, default: Any = None) -> Any:
            if base is None:
                return default
            if isinstance(base, Mapping):
                return base.get(key, default)
            return getattr(base, key, default)

        base_sink = base_get("trace_sink")
        if self.gateway.trace_sink is not None:
            trace_sink: Callable[[dict[str, Any]], None] | None = (
                self.gateway.emit_trace
            )
        else:
            trace_sink = base_sink
        kp_id = state.get("kp_id")
        if kp_id is None and isinstance(kp, dict):
            kp_id = kp.get("id")
        fallback_equations = material.get("equations")
        if not fallback_equations:
            fallback_equations = base_get("fallback_equations")
        return ToolContext(
            trace_id=state.get("trace_id") or base_get("trace_id"),
            thread_id=state.get("thread_id") or base_get("thread_id"),
            lesson_session_id=state.get("lesson_session_id")
            or base_get("lesson_session_id"),
            kp_id=kp_id if kp_id is not None else base_get("kp_id"),
            trace_sink=trace_sink,
            repos=base_get("repos") or state.get("repos") or state.get("tool_repos"),
            db_path=base_get("db_path")
            or state.get("db_path")
            or state.get("tool_db_path"),
            conn=base_get("conn") or state.get("tool_conn"),
            fallback_equations=fallback_equations,
            fallback_kp=base_get("fallback_kp") or (kp if isinstance(kp, dict) else None),
            max_results=int(base_get("max_results", DEFAULT_MAX_RESULTS) or DEFAULT_MAX_RESULTS),
        )

    def _emit_tool_summary(
        self, summary: dict[str, Any], started: float
    ) -> None:
        event = dict(summary)
        event["type"] = "explain_tool_summary"
        event["latency_ms"] = int((time.perf_counter() - started) * 1000)
        self.last_tool_summary = dict(event)
        self.gateway.emit_trace(event)

    def _ground_and_emit(
        self,
        *,
        raw_text: str,
        chunks: list[str],
        allowed: list[str],
        kp: dict[str, Any],
        material: dict[str, Any],
        summary: dict[str, Any],
        on_chunk: Callable[[str], None],
        fallback_prefix: str | None = None,
    ) -> str:
        """对最终文本做 grounding 检查；不通过则替换为确定性 fallback。"""
        grounding = check_grounding(raw_text, allowed)
        summary["grounding_checked"] = True
        summary["grounded"] = bool(grounding["grounded"])
        summary["formula_used"] = bool(grounding["formula_used"])
        summary["ungrounded_detected"] = bool(grounding["ungrounded_formulas"])
        if not str(raw_text or "").strip():
            fallback_text = deterministic_fallback_explanation(kp, allowed)
            fallback_check = check_grounding(fallback_text, allowed)
            summary["grounded"] = bool(fallback_check["grounded"])
            summary["formula_used"] = bool(fallback_check["formula_used"])
            summary["fallback"] = fallback_prefix or "empty"
            summary["fallback_used"] = True
            on_chunk(fallback_text)
            return fallback_text
        if not grounding["grounded"]:
            fallback_text = deterministic_fallback_explanation(kp, allowed)
            fallback_check = check_grounding(fallback_text, allowed)
            summary["grounded"] = bool(fallback_check["grounded"])
            summary["formula_used"] = bool(fallback_check["formula_used"])
            summary["fallback"] = fallback_prefix or "ungrounded"
            summary["fallback_used"] = True
            on_chunk(fallback_text)
            return fallback_text
        if chunks:
            for chunk in chunks:
                if chunk:
                    on_chunk(chunk)
        else:
            on_chunk(raw_text)
        return raw_text

    def _finalize_stream_grounding(
        self,
        *,
        raw_text: str,
        allowed: list[str],
        kp: dict[str, Any],
        summary: dict[str, Any],
        on_chunk: Callable[[str], None],
        emitted: bool,
    ) -> str:
        """流式输出后的 grounding 检查：已流出的 token 不撤回；不合格时返回 fallback 文本供快照替换。"""
        grounding = check_grounding(raw_text, allowed)
        summary["grounding_checked"] = True
        summary["grounded"] = bool(grounding["grounded"])
        summary["formula_used"] = bool(grounding["formula_used"])
        summary["ungrounded_detected"] = bool(grounding["ungrounded_formulas"])
        is_empty = not str(raw_text or "").strip()
        if is_empty:
            fallback_text = deterministic_fallback_explanation(kp, allowed)
            fallback_check = check_grounding(fallback_text, allowed)
            summary["grounded"] = bool(fallback_check["grounded"])
            summary["formula_used"] = bool(fallback_check["formula_used"])
            summary["fallback"] = "empty"
            summary["fallback_used"] = True
            if not emitted:
                on_chunk(fallback_text)
            return fallback_text
        if not grounding["grounded"]:
            # 流式模式已把 token 发给前端，不能撤回；保留原文并在 trace 里标记 ungrounded。
            # （严格的“不合格即替换为确定性 fallback”只在非流式/缓冲路径生效。）
            return raw_text
        return raw_text

    def _explain_stream_with_tools_live(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
        on_chunk: Callable[[str], None],
    ) -> Explanation:
        """真流式 tool 循环：第 1 步带 tools 流式（可边出 token 边累积 tool_calls），需要工具时第 2 步流式。"""
        started = time.perf_counter()
        trace_id = state.get("trace_id")
        segment = material.get("segment")
        segment_id = (
            segment.get("segment_id") if isinstance(segment, dict) else None
        )
        kp_id = state.get("kp_id")
        if kp_id is None and isinstance(material.get("kp"), dict):
            kp_id = material["kp"].get("id")
        system = compose_explain_prompt(
            _subject_code(material),
            strategy,
            review_timeout=bool(state.get("review_timeout")),
            explain_tools=True,
        )
        prompt_hash = _prompt_hash(system)
        base_messages = self._messages(
            system,
            _context_payload(kp, material, state),
            "请按当前 strategy 讲解这一段的当前 KP；不要提前给出练习答案。",
        )
        task_metadata = {
            "trace_id": trace_id,
            "prompt_hash": prompt_hash,
            "kp_id": kp_id,
            "strategy": strategy,
        }
        tool_ctx = self._tool_ctx(kp, material, state)
        summary: dict[str, Any] = {
            "enabled": True,
            "provider_supports_tools": True,
            "max_steps": MAX_EXPLAIN_STEPS,
            "steps": 0,
            "tool_calls_requested": 0,
            "tool_names": [],
            "tool_called": False,
            "tool_ok": None,
            "tool_result_count": 0,
            "denied": 0,
            "errors": 0,
            "error_codes": [],
            "grounded": None,
            "formula_used": False,
            "ungrounded_detected": False,
            "grounding_checked": False,
            "fallback": None,
            "fallback_used": False,
            "streamed": True,
            "trace_id": trace_id,
            "kp_id": kp_id,
            "segment_id": segment_id,
        }
        emitted = False

        def forward(chunk: str) -> None:
            nonlocal emitted
            if chunk:
                emitted = True
                on_chunk(chunk)

        def finish() -> None:
            self._emit_tool_summary(summary, started)

        try:
            tools = openai_tool_definitions(allowlist=self.tool_allowlist)
            summary["steps"] += 1
            plan_request = LLMRequest(
                messages=list(base_messages),
                metadata={
                    **task_metadata,
                    "purpose": "explain_tool_plan",
                },
                max_tokens=self.explain_max_tokens,
                tools=tools,
                tool_choice="auto",
            )
            try:
                plan_response = self.gateway.stream(plan_request, forward)
            except Exception:
                # tools 流式规划失败：降级为无工具流式讲解（仍受 max_steps=2 限制）。
                summary["steps"] += 1
                summary["fallback"] = "plan_error"
                summary["fallback_used"] = True
                stream_request = LLMRequest(
                    messages=list(base_messages),
                    metadata={**task_metadata, "purpose": "explain"},
                    max_tokens=self.explain_max_tokens,
                )
                before = emitted
                response = self.gateway.stream(stream_request, forward)
                raw_text = response.text or ""
                allowed = collect_allowed_formulas(material, None)
                text = self._finalize_stream_grounding(
                    raw_text=raw_text,
                    allowed=allowed,
                    kp=kp,
                    summary=summary,
                    on_chunk=on_chunk,
                    emitted=emitted or before,
                )
                finish()
                return Explanation(text=text, strategy=strategy)

            tool_calls = list(getattr(plan_response, "tool_calls", None) or [])
            if not tool_calls:
                raw_text = plan_response.text or ""
                allowed = collect_allowed_formulas(material, None)
                text = self._finalize_stream_grounding(
                    raw_text=raw_text,
                    allowed=allowed,
                    kp=kp,
                    summary=summary,
                    on_chunk=on_chunk,
                    emitted=emitted,
                )
                finish()
                return Explanation(text=text, strategy=strategy)

            # 最多执行 1 次工具调用（多出的忽略，不进入第 3 步）。
            selected = tool_calls[0]
            summary["tool_calls_requested"] = len(tool_calls)
            if len(tool_calls) > MAX_TOOL_CALLS:
                summary["extra_tool_calls"] = len(tool_calls) - MAX_TOOL_CALLS
            summary["tool_names"] = [selected.name]
            summary["tool_called"] = True
            try:
                parsed_args = json.loads(selected.arguments or "{}")
            except Exception:
                parsed_args = None
            result = execute_tool(
                selected.name,
                parsed_args,
                tool_ctx,
                allowlist=self.tool_allowlist,
                timeout_s=self.tool_timeout_s,
                registry=self.tool_registry,
            )
            tool_data: Any = None
            if result.ok:
                tool_data = result.data
                summary["tool_ok"] = True
                summary["tool_result_count"] = 1
            else:
                summary["tool_ok"] = False
                if result.error_code == "tool_denied":
                    summary["denied"] = 1
                else:
                    summary["errors"] = 1
                error_code = result.error_code or "tool_error"
                summary["error_codes"].append(error_code)
                summary["fallback"] = error_code
                summary["fallback_used"] = True

            call_id = selected.id or "call_1"
            raw_args = (
                selected.arguments
                if isinstance(selected.arguments, str) and selected.arguments.strip()
                else "{}"
            )
            assistant_message = {
                "role": "assistant",
                "content": plan_response.text or "",
                "tool_calls": [
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": selected.name,
                            "arguments": raw_args,
                        },
                    }
                ],
            }
            if result.ok:
                content = json.dumps(result.data, ensure_ascii=False, default=str)
            else:
                content = json.dumps(
                    {
                        "ok": False,
                        "error_code": result.error_code,
                        "error": result.error,
                    },
                    ensure_ascii=False,
                    default=str,
                )
            tool_message = {
                "role": "tool",
                "tool_call_id": call_id,
                "content": content[:6000],
            }

            summary["steps"] += 1
            final_request = LLMRequest(
                messages=[*base_messages, assistant_message, tool_message],
                metadata={
                    **task_metadata,
                    "purpose": "explain",
                    "tool_used": True,
                },
                max_tokens=self.explain_max_tokens,
            )
            response = self.gateway.stream(final_request, forward)
            raw_text = response.text or ""
            allowed = collect_allowed_formulas(
                material, tool_data if result.ok else None
            )
            text = self._finalize_stream_grounding(
                raw_text=raw_text,
                allowed=allowed,
                kp=kp,
                summary=summary,
                on_chunk=on_chunk,
                emitted=emitted,
            )
            finish()
            return Explanation(text=text, strategy=strategy)
        except Exception:
            summary["fallback"] = summary.get("fallback") or "llm_error"
            summary["fallback_used"] = True
            finish()
            raise

    def _explain_stream_with_tools(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
        on_chunk: Callable[[str], None],
    ) -> Explanation:
        if bool(getattr(self.gateway.provider, "supports_stream_tools", False)):
            return self._explain_stream_with_tools_live(
                kp, material, state, strategy, on_chunk
            )
        started = time.perf_counter()
        trace_id = state.get("trace_id")
        segment = material.get("segment")
        segment_id = (
            segment.get("segment_id") if isinstance(segment, dict) else None
        )
        kp_id = state.get("kp_id")
        if kp_id is None and isinstance(material.get("kp"), dict):
            kp_id = material["kp"].get("id")
        system = compose_explain_prompt(
            _subject_code(material),
            strategy,
            review_timeout=bool(state.get("review_timeout")),
            explain_tools=True,
        )
        prompt_hash = _prompt_hash(system)
        base_messages = self._messages(
            system,
            _context_payload(kp, material, state),
            "请按当前 strategy 讲解这一段的当前 KP；不要提前给出练习答案。",
        )
        task_metadata = {
            "trace_id": trace_id,
            "prompt_hash": prompt_hash,
            "kp_id": kp_id,
            "strategy": strategy,
        }
        tool_ctx = self._tool_ctx(kp, material, state)
        summary: dict[str, Any] = {
            "enabled": True,
            "provider_supports_tools": True,
            "max_steps": MAX_EXPLAIN_STEPS,
            "steps": 0,
            "tool_calls_requested": 0,
            "tool_names": [],
            "tool_called": False,
            "tool_ok": None,
            "tool_result_count": 0,
            "denied": 0,
            "errors": 0,
            "error_codes": [],
            "grounded": None,
            "formula_used": False,
            "ungrounded_detected": False,
            "grounding_checked": False,
            "fallback": None,
            "fallback_used": False,
            "trace_id": trace_id,
            "kp_id": kp_id,
            "segment_id": segment_id,
        }
        emitted = False

        def finish() -> None:
            nonlocal emitted
            if emitted:
                return
            emitted = True
            self._emit_tool_summary(summary, started)

        try:
            # 第 1 步：带 tools 的非流式 planning 调用。
            tools = openai_tool_definitions(allowlist=self.tool_allowlist)
            summary["steps"] += 1
            plan_request = LLMRequest(
                messages=list(base_messages),
                metadata={
                    **task_metadata,
                    "purpose": "explain_tool_plan",
                },
                max_tokens=self.explain_max_tokens,
                tools=tools,
                tool_choice="auto",
            )
            try:
                plan_response = self.gateway.complete(plan_request)
            except Exception:
                # planning 失败：降级为无工具流式讲解（仍受 max_steps=2 限制）。
                summary["steps"] += 1
                summary["fallback"] = "plan_error"
                summary["fallback_used"] = True
                stream_request = LLMRequest(
                    messages=list(base_messages),
                    metadata={**task_metadata, "purpose": "explain"},
                    max_tokens=self.explain_max_tokens,
                )
                chunks: list[str] = []
                response = self.gateway.stream(stream_request, chunks.append)
                raw_text = response.text or "".join(chunks)
                allowed = collect_allowed_formulas(material, None)
                text = self._ground_and_emit(
                    raw_text=raw_text,
                    chunks=chunks,
                    allowed=allowed,
                    kp=kp,
                    material=material,
                    summary=summary,
                    on_chunk=on_chunk,
                )
                finish()
                return Explanation(text=text, strategy=strategy)

            tool_calls = list(getattr(plan_response, "tool_calls", None) or [])
            if not tool_calls:
                # 不需要工具：planning 调用本身即最终讲解（steps=1）。
                raw_text = plan_response.text or ""
                if not raw_text.strip():
                    # 模型没给正文：用无工具流式补一次（仍是第 2 步）。
                    summary["steps"] += 1
                    stream_request = LLMRequest(
                        messages=list(base_messages),
                        metadata={**task_metadata, "purpose": "explain"},
                        max_tokens=self.explain_max_tokens,
                    )
                    chunks = []
                    response = self.gateway.stream(stream_request, chunks.append)
                    raw_text = response.text or "".join(chunks)
                    allowed = collect_allowed_formulas(material, None)
                    text = self._ground_and_emit(
                        raw_text=raw_text,
                        chunks=chunks,
                        allowed=allowed,
                        kp=kp,
                        material=material,
                        summary=summary,
                        on_chunk=on_chunk,
                    )
                else:
                    allowed = collect_allowed_formulas(material, None)
                    text = self._ground_and_emit(
                        raw_text=raw_text,
                        chunks=[raw_text],
                        allowed=allowed,
                        kp=kp,
                        material=material,
                        summary=summary,
                        on_chunk=on_chunk,
                    )
                finish()
                return Explanation(text=text, strategy=strategy)

            # 最多执行 1 次工具调用（多出的忽略，不进入第 3 步）。
            selected = tool_calls[0]
            summary["tool_calls_requested"] = len(tool_calls)
            if len(tool_calls) > MAX_TOOL_CALLS:
                summary["extra_tool_calls"] = len(tool_calls) - MAX_TOOL_CALLS
            summary["tool_names"] = [selected.name]
            summary["tool_called"] = True
            try:
                parsed_args = json.loads(selected.arguments or "{}")
            except Exception:
                parsed_args = None
            result = execute_tool(
                selected.name,
                parsed_args,
                tool_ctx,
                allowlist=self.tool_allowlist,
                timeout_s=self.tool_timeout_s,
                registry=self.tool_registry,
            )
            tool_data: Any = None
            if result.ok:
                tool_data = result.data
                summary["tool_ok"] = True
                summary["tool_result_count"] = 1
            else:
                summary["tool_ok"] = False
                if result.error_code == "tool_denied":
                    summary["denied"] = 1
                else:
                    summary["errors"] = 1
                error_code = result.error_code or "tool_error"
                summary["error_codes"].append(error_code)
                summary["fallback"] = error_code
                summary["fallback_used"] = True

            call_id = selected.id or "call_1"
            raw_args = (
                selected.arguments
                if isinstance(selected.arguments, str) and selected.arguments.strip()
                else "{}"
            )
            assistant_message = {
                "role": "assistant",
                "content": plan_response.text or "",
                "tool_calls": [
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": selected.name,
                            "arguments": raw_args,
                        },
                    }
                ],
            }
            if result.ok:
                content = json.dumps(result.data, ensure_ascii=False, default=str)
            else:
                content = json.dumps(
                    {
                        "ok": False,
                        "error_code": result.error_code,
                        "error": result.error,
                    },
                    ensure_ascii=False,
                    default=str,
                )
            tool_message = {
                "role": "tool",
                "tool_call_id": call_id,
                "content": content[:6000],
            }

            # 第 2 步：带 tool 结果的最终流式讲解（不再带 tools，防止二次调用）。
            summary["steps"] += 1
            final_request = LLMRequest(
                messages=[*base_messages, assistant_message, tool_message],
                metadata={
                    **task_metadata,
                    "purpose": "explain",
                    "tool_used": True,
                },
                max_tokens=self.explain_max_tokens,
            )
            chunks = []
            response = self.gateway.stream(final_request, chunks.append)
            raw_text = response.text or "".join(chunks)
            allowed = collect_allowed_formulas(material, tool_data if result.ok else None)
            text = self._ground_and_emit(
                raw_text=raw_text,
                chunks=chunks,
                allowed=allowed,
                kp=kp,
                material=material,
                summary=summary,
                on_chunk=on_chunk,
            )
            finish()
            return Explanation(text=text, strategy=strategy)
        except Exception:
            if not emitted:
                summary["fallback"] = summary.get("fallback") or "llm_error"
                summary["fallback_used"] = True
                finish()
            raise

    def explain_stream(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
        on_chunk: Callable[[str], None],
    ) -> Explanation:
        supports_tools = self._provider_supports_tools()
        if self.explain_tools and supports_tools:
            return self._explain_stream_with_tools(
                kp, material, state, strategy, on_chunk
            )
        self.last_tool_summary = {
            "enabled": False,
            "provider_supports_tools": supports_tools,
            "reason": (
                "disabled"
                if not self.explain_tools
                else "provider_unsupported"
            ),
            "max_steps": MAX_EXPLAIN_STEPS,
            "steps": 1,
            "tool_called": False,
            "grounded": None,
            "fallback_used": False,
        }
        system = compose_explain_prompt(
            _subject_code(material),
            strategy,
            review_timeout=bool(state.get("review_timeout")),
        )
        request = LLMRequest(
            messages=self._messages(
                system,
                _context_payload(kp, material, state),
                "请按当前 strategy 讲解这一段的当前 KP；不要提前给出练习答案。",
            ),
            metadata={
                "purpose": "explain",
                "trace_id": state.get("trace_id"),
                "prompt_hash": _prompt_hash(system),
                "kp_id": material.get("kp", {}).get("id") if isinstance(material.get("kp"), dict) else None,
                "strategy": strategy,
            },
            max_tokens=self.explain_max_tokens,
        )
        response = self.gateway.stream(request, on_chunk)
        return Explanation(text=response.text, strategy=strategy)

    def answer(
        self,
        question: str,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
    ) -> str:
        prompts = load_followup_prompts(_subject_code(material))
        system = "\n\n".join(prompts.values())
        clarify = _is_clarification(state)
        if clarify:
            system += "\n\n" + read_prompt("followup/clarify.md")
        payload = {
            "question": question,
            "kp": kp,
            "blocks": material.get("blocks", []),
            "equations": material.get("equations", []),
            "visuals": material.get("visuals", []),
            "memory": (state.get("memory_pack") or {}).get("entries", []),
            "current_item_version_id": state.get("current_item_version_id"),
            "current_item": state.get("current_item"),
            "current_segment": state.get("current_segment"),
            "last_node": state.get("last_node"),
            "last_feedback": state.get("last_feedback"),
            "last_verdict": state.get("last_verdict"),
            "weak_kps": material.get("weak_kps", []),
            "review_timeout": bool(state.get("review_timeout")),
            "student_answer": (
                state.get("last_submission")
                if state.get("last_node") in ("grade", "review_feedback")
                else None
            ),
        }
        request = LLMRequest(
            messages=self._messages(
                system,
                payload,
                "只输出 feedback、diagnosis 两个字段的 JSON。证据从 question 逐字复制，保留原符号和空格。"
                if clarify else "请回答学生追问；回答完把话筒交还给学生。",
            ),
            max_tokens=self.feedback_max_tokens if clarify else self.followup_max_tokens,
            metadata={
                "purpose": "followup",
                "trace_id": state.get("trace_id"),
                "prompt_hash": _prompt_hash(system),
                "last_node": state.get("last_node"),
            },
        )
        raw = self.gateway.complete(request).text
        if clarify:
            return _parse_feedback(raw, "clarification", question)
        return raw

    def answer_stream(
        self,
        question: str,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        on_chunk: Callable[[str], None],
    ) -> str:
        if _is_clarification(state):
            # Buffer the structured response so internal evidence never enters the stream.
            reply = self.answer(question, kp, material, state)
            if reply:
                on_chunk(str(reply))
            return reply
        prompts = load_followup_prompts(_subject_code(material))
        system = "\n\n".join(prompts.values())
        payload = {
            "question": question,
            "kp": kp,
            "blocks": material.get("blocks", []),
            "equations": material.get("equations", []),
            "visuals": material.get("visuals", []),
            "memory": (state.get("memory_pack") or {}).get("entries", []),
            "current_item_version_id": state.get("current_item_version_id"),
            "current_item": state.get("current_item"),
            "current_segment": state.get("current_segment"),
            "last_node": state.get("last_node"),
            "last_feedback": state.get("last_feedback"),
            "last_verdict": state.get("last_verdict"),
            "weak_kps": material.get("weak_kps", []),
            "review_timeout": bool(state.get("review_timeout")),
            "student_answer": (
                state.get("last_submission")
                if state.get("last_node") in ("grade", "review_feedback")
                else None
            ),
        }
        request = LLMRequest(
            messages=self._messages(
                system,
                payload,
                "请回答学生追问；回答完把话筒交还给学生。",
            ),
            max_tokens=self.followup_max_tokens,
            metadata={
                "purpose": "followup",
                "trace_id": state.get("trace_id"),
                "prompt_hash": _prompt_hash(system),
                "last_node": state.get("last_node"),
            },
        )
        return self.gateway.stream(request, on_chunk).text

    def hint(
        self,
        item: dict[str, Any],
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        hint_level: int,
    ) -> str:
        prompts = load_hint_prompts(_subject_code(material))
        system = "\n\n".join(prompts.values())
        memory = state.get("memory_pack") or {}
        entries = memory.get("entries") if isinstance(memory, dict) else []
        level = int(hint_level)
        payload = {
            "hint_level": level,
            "item": {
                "stem": str(item.get("stem") or ""),
                "answer_type": item.get("answer_type"),
                # 只给公开字段（key/label/unit/kind），绝不给 value/tolerance。
                "fields": public_fields_from_spec(item),
            },
            # 仅作思路顺序的 grounding；prompt 禁止照抄结果数值/答案句。
            "solution_steps": parse_solution_steps(item),
            "kp": kp,
            "blocks": [
                {
                    "title": block.get("title"),
                    "text": str(block.get("text") or "")[:500],
                }
                for block in material.get("blocks", [])
            ],
            "equations": material.get("equations", []),
            "memory": entries or [],
        }
        request = LLMRequest(
            messages=self._messages(
                system,
                payload,
                f"请输出第 {level} 级提示正文；不要给最终答案或完整解法。",
            ),
            max_tokens=self.hint_max_tokens,
            metadata={
                "purpose": "hint",
                "trace_id": state.get("trace_id"),
                "prompt_hash": _prompt_hash(system),
                "hint_level": level,
            },
        )
        return self.gateway.complete(request).text

    def feedback(
        self,
        item: dict[str, Any],
        submitted: str,
        result: GradeResult,
        *,
        trace_id: str | None = None,
    ) -> str:
        system = (
            read_prompt("system/base.md")
            + "\n\n"
            + read_prompt("teachers/generic.md")
            + "\n\n"
            + read_prompt("feedback/grade.md")
        )
        verdict_name = {
            0: "incorrect",
            1: "correct",
            2: "needs_judge",
            3: "partial",
            4: "error",
            5: "not_graded",
        }.get(int(result.verdict), "needs_judge")
        payload = {
            "stem": item.get("stem", ""),
            "reference_answer": item.get("answer", ""),
            "submitted": submitted,
            "verdict": verdict_name,
            "score": result.score,
            "detail": result.detail,
        }
        request = LLMRequest(
            messages=self._messages(
                system,
                payload,
                "请生成简短反馈。",
            ),
            max_tokens=self.feedback_max_tokens,
            metadata={
                "purpose": "feedback",
                "trace_id": trace_id,
                "prompt_hash": _prompt_hash(system),
            },
        )
        return _parse_feedback(self.gateway.complete(request).text, verdict_name, submitted)


class FeedbackText(str):
    """Student-facing feedback with optional unconfirmed evidence."""

    diagnosis: dict[str, str] | None = None


def _is_clarification(state: dict[str, Any]) -> bool:
    diagnosis = (state.get("last_verdict") or {}).get("diagnosis") or {}
    return state.get("last_node") == "grade" and diagnosis.get("status") in (
        "candidate", "discussed", "revised"
    )


def _parse_feedback(
    raw: str, verdict: str, submitted: str
) -> FeedbackText:
    revision = verdict == "clarification"
    body = raw.strip()
    if body.startswith("```") and body.endswith("```"):
        body = body[3:-3].removeprefix("json").strip()
    if not body.startswith(("{", "[")):
        return FeedbackText(raw)
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return FeedbackText("")
    if not isinstance(data, dict) or not isinstance(data.get("feedback"), str):
        return FeedbackText("")
    feedback = FeedbackText(data["feedback"].strip())
    candidate = data.get("diagnosis")
    if verdict not in ("incorrect", "partial", "clarification") or not isinstance(candidate, dict):
        return feedback
    # API numeric submissions are JSON objects. Keys and JSON punctuation
    # are not student evidence.
    values = [submitted]
    if not revision and submitted.lstrip().startswith("{"):
        try:
            decoded = json.loads(submitted)
            if isinstance(decoded, dict):
                values = []
                for value in decoded.values():
                    if isinstance(value, str):
                        values.append(value)
                    elif isinstance(value, dict):
                        if value.get("kind") == "short_text" and isinstance(value.get("text"), str):
                            values.append(value["text"])
                        elif value.get("kind") == "numeric" and isinstance(value.get("values"), dict):
                            values.extend(v for v in value["values"].values() if isinstance(v, str))
        except (ValueError, RecursionError):
            pass
    category = candidate.get("category")
    evidence = candidate.get("evidence")
    question = candidate.get("question")
    if (
        category in ("concept", "formula", "calculation", "unit", "reading", "unknown")
        and isinstance(evidence, str)
        and 0 < len(evidence.strip()) <= 160
        and any(evidence.strip() in value for value in values)
        and (revision or (isinstance(question, str) and 0 < len(question.strip()) <= 160))
    ):
        # A final value alone cannot establish how the student obtained it.
        if re.fullmatch(r"[+−-]?[\d.,]+(?:[eE][+-]?\d+)?(?:\s*[a-zA-Z%°μΩ]+)?", evidence.strip()):
            category = "unknown"
        elif category == "unit" and not re.search(r"[a-wy-zA-WY-Z%°μΩ\u4e00-\u9fff]", evidence):
            category = "unknown"
        if revision:
            if category != "unknown" and feedback:
                feedback.diagnosis = {
                    "category": category, "evidence": evidence.strip(), "status": "revised",
                }
            return feedback
        feedback.diagnosis = {
            "category": category,
            "evidence": evidence.strip(),
            "question": question.strip(),
            "status": "candidate",
        }
    return feedback
