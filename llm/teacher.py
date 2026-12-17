"""基于 LLMGateway 的 Teacher 实现（OpenAI 兼容 provider 通用）。"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Callable

from runtime.teaching.contracts import Explanation, GradeResult
from runtime.teaching.hints import parse_solution_steps, public_fields_from_spec
from runtime.teaching.prompts import (
    compose_explain_prompt,
    load_followup_prompts,
    load_hint_prompts,
    read_prompt,
)

from .gateway import LLMGateway
from .types import LLMRequest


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
    ) -> None:
        self.gateway = gateway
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

    def explain_stream(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
        on_chunk: Callable[[str], None],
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
            max_tokens=400,
            metadata={
                "purpose": "followup",
                "trace_id": state.get("trace_id"),
                "prompt_hash": _prompt_hash(system),
                "last_node": state.get("last_node"),
            },
        )
        return self.gateway.complete(request).text

    def answer_stream(
        self,
        question: str,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        on_chunk: Callable[[str], None],
    ) -> str:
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
            max_tokens=400,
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
        return self.gateway.complete(request).text
