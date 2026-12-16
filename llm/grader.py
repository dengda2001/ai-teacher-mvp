"""基于 LLMGateway 的 Grader：numeric 规则判分 + short_text LLM judge（OpenAI 兼容 provider 通用）。"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from domain.enums import Verdict
from runtime.teaching.contracts import GradeResult
from runtime.teaching.prompts import read_prompt

from .gateway import LLMGateway
from .types import LLMError, LLMRequest

_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    try:
        return float(text)
    except ValueError:
        match = _NUMBER_RE.search(text)
        return float(match.group(0)) if match else None


def _parse_spec(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    return None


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
            return self._grade_numeric(item, submitted)
        if answer_type == 3:
            return self._grade_short_text(item, submitted, trace_id=trace_id)
        return GradeResult(
            verdict=int(Verdict.NEEDS_JUDGE),
            score=None,
            detail=f"M1a 暂不支持 answer_type={answer_type}",
        )

    def _grade_numeric(self, item: dict[str, Any], submitted: str) -> GradeResult:
        if not submitted.strip():
            return GradeResult(
                verdict=int(Verdict.INCORRECT),
                score=0.0,
                detail="空答案",
            )
        spec = _parse_spec(item.get("answer_spec"))
        if spec is None:
            return GradeResult(
                verdict=int(Verdict.NEEDS_JUDGE),
                score=None,
                detail="numeric 题缺少 answer_spec",
            )
        fields = spec.get("fields") or spec.get("values") or []
        if not isinstance(fields, list) or not fields:
            return GradeResult(
                verdict=int(Verdict.NEEDS_JUDGE),
                score=None,
                detail="numeric answer_spec 没有 fields/values",
            )

        submitted_data: Any = submitted
        try:
            parsed = json.loads(submitted)
            if isinstance(parsed, dict):
                submitted_data = parsed
        except (json.JSONDecodeError, TypeError):
            pass

        if isinstance(submitted_data, dict):
            data = submitted_data
        elif len(fields) == 1:
            data = {str(fields[0].get("key") or fields[0].get("label")): submitted_data}
        else:
            return GradeResult(
                verdict=int(Verdict.NEEDS_JUDGE),
                score=None,
                detail="numeric 提交不是多字段 JSON",
            )

        correct = 0
        wrong_keys: list[str] = []
        for field in fields:
            if not isinstance(field, dict):
                return GradeResult(
                    verdict=int(Verdict.NEEDS_JUDGE),
                    score=None,
                    detail="numeric field 格式错误",
                )
            key = field.get("key") or field.get("label")
            expected = _as_float(field.get("value"))
            if key is None or expected is None:
                return GradeResult(
                    verdict=int(Verdict.NEEDS_JUDGE),
                    score=None,
                    detail="numeric field 缺少 key/value",
                )
            raw = data.get(str(key), data.get(field.get("label")))
            got = _as_float(raw)
            tolerance = abs(float(field.get("tolerance") or 0.0))
            if got is not None and abs(got - expected) <= tolerance + 1e-9:
                correct += 1
            else:
                wrong_keys.append(str(key))

        total = len(fields)
        score = correct / total
        if correct == total:
            verdict = Verdict.CORRECT
        elif correct == 0:
            verdict = Verdict.INCORRECT
        else:
            verdict = Verdict.PARTIAL
        detail = "全部正确" if correct == total else f"需检查字段：{', '.join(wrong_keys)}"
        return GradeResult(verdict=int(verdict), score=score, detail=detail)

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
