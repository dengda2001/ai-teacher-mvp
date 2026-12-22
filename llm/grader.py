"""基于 LLMGateway 的 Grader：numeric 规则判分 + short_text LLM judge（OpenAI 兼容 provider 通用）。"""
from __future__ import annotations

import hashlib
import json
from typing import Any

from domain.enums import Verdict
from runtime.teaching.contracts import GradeResult
from runtime.teaching.prompts import read_prompt

from .gateway import LLMGateway
from .multipart_grade import grade_multipart
from .numeric_grade import grade_numeric
from .types import LLMError, LLMRequest


class LLMGrader:
    def __init__(self, gateway: LLMGateway) -> None:
        self.gateway = gateway

    def __call__(
        self,
        item: dict[str, Any],
        submitted: str,
        *,
        trace_id: str | None = None,
    ) -> GradeResult:
        answer_type = int(item.get("answer_type", 3))
        if answer_type == 0:
            return grade_numeric(item, submitted, gateway=self.gateway, trace_id=trace_id)
        if answer_type == 4:
            return grade_multipart(item, submitted, gateway=self.gateway, trace_id=trace_id)
        if answer_type == 3:
            return self._grade_short_text(item, submitted, trace_id=trace_id)
        return GradeResult(
            verdict=int(Verdict.NEEDS_JUDGE),
            score=None,
            detail=f"M1a 暂不支持 answer_type={answer_type}",
        )

    def _grade_short_text(
        self,
        item: dict[str, Any],
        submitted: str,
        *,
        trace_id: str | None = None,
    ) -> GradeResult:
        if not submitted.strip():
            return GradeResult(
                verdict=int(Verdict.INCORRECT),
                score=0.0,
                detail="空答案",
            )
        if not str(item.get("answer") or "").strip():
            return GradeResult(
                verdict=int(Verdict.NEEDS_JUDGE),
                score=None,
                detail="参考答案为空",
            )
        system = read_prompt("eval/judge.md")
        payload = {
            "stem": item.get("stem", ""),
            "reference_answer": item.get("answer", ""),
            "student_answer": submitted,
        }
        request = LLMRequest(
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                {"role": "user", "content": "请只输出 JSON。"},
            ],
            max_tokens=300,
            metadata={
                "purpose": "judge",
                "trace_id": trace_id,
                "prompt_hash": hashlib.sha256(system.encode("utf-8")).hexdigest()[:12],
            },
        )
        try:
            data, _ = self.gateway.complete_json(request)
        except LLMError as exc:
            return GradeResult(
                verdict=int(Verdict.NEEDS_JUDGE),
                score=None,
                detail=f"judge 失败：{exc}",
            )

        raw_verdict = str(data.get("verdict", "")).strip().lower()
        mapping = {
            "correct": Verdict.CORRECT,
            "incorrect": Verdict.INCORRECT,
            "partial": Verdict.PARTIAL,
            "needs_judge": Verdict.NEEDS_JUDGE,
        }
        verdict = mapping.get(raw_verdict)
        if verdict is None:
            return GradeResult(
                verdict=int(Verdict.NEEDS_JUDGE),
                score=None,
                detail="judge 返回未知 verdict",
            )
        raw_score = data.get("score")
        try:
            score_value = float(raw_score) if raw_score is not None else None
        except (TypeError, ValueError):
            score_value = None

        # score 与 verdict 对齐并裁剪到 0–1。
        if verdict == Verdict.CORRECT:
            score = 1.0
        elif verdict == Verdict.INCORRECT:
            score = 0.0
        elif verdict == Verdict.PARTIAL:
            score = 0.5 if score_value is None else min(0.99, max(0.01, score_value))
        else:
            score = None
        return GradeResult(
            verdict=int(verdict),
            score=score,
            detail=str(data.get("detail") or ""),
        )
