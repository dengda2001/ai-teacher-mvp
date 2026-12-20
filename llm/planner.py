"""基于 LLMGateway 的讲解分段 Planner（OpenAI 兼容 provider 通用）。"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any

from runtime.teaching.prompts import load_plan_prompts

from .gateway import LLMGateway
from .types import LLMError, LLMRequest


def _subject_code(material: dict[str, Any]) -> str | None:
    subject = material.get("subject") or {}
    if isinstance(subject, dict):
        return subject.get("code")
    return None


class LLMPlanner:
    def __init__(
        self,
        gateway: LLMGateway,
        *,
        plan_max_tokens: int | None = None,
    ) -> None:
        self.gateway = gateway
        if plan_max_tokens is None:
            raw = os.environ.get("LLM_PLAN_MAX_TOKENS", "").strip()
            try:
                plan_max_tokens = int(raw) if raw else 4096
            except ValueError:
                plan_max_tokens = 4096
        self.plan_max_tokens = max(512, int(plan_max_tokens))

    def plan_segments(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
    ) -> list[dict[str, Any]]:
        prompts = load_plan_prompts(_subject_code(material), strategy)
        system = "\n\n".join(prompts.values())
        payload = {
            "kp": kp,
            "strategy": strategy,
            "equations": material.get("equations", []),
            "visuals": material.get("visuals", []),
            "blocks": [
                {
                    "id": block.get("id"),
                    "title": block.get("title"),
                    "text": str(block.get("text") or "")[:500],
                }
                for block in material.get("blocks", [])
            ],
        }
        request = LLMRequest(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                {"role": "user", "content": "请只输出 JSON 分段计划。"},
            ],
            max_tokens=self.plan_max_tokens,
            metadata={
                "purpose": "explain_plan",
                "trace_id": state.get("trace_id"),
                "prompt_hash": hashlib.sha256(system.encode("utf-8")).hexdigest()[:12],
                "strategy": strategy,
            },
        )
        data, _ = self.gateway.complete_json(request)
        segments = data.get("segments")
        if not isinstance(segments, list):
            raise LLMError("planner 输出缺少 segments 列表", retryable=False)
        return segments
