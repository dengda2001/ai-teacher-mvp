"""Shared deterministic numerical scoring for the dev and model-backed teachers."""
from __future__ import annotations

import json
import math
from typing import Any

from domain.enums import Verdict
from runtime.teaching.contracts import GradeResult

from .gateway import LLMGateway
from .mixed_grade import grade_mixed
from .numeric_input import parse_quantity


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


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


def grade_numeric(
    item: dict[str, Any], submitted: str, *,
    gateway: LLMGateway | None = None, trace_id: str | None = None,
) -> GradeResult:
    spec = _parse_spec(item.get("answer_spec"))
    calculation = _grade_calculation(spec, submitted)
    if spec and spec.get("written"):
        return grade_mixed(item, spec, submitted, calculation, gateway, trace_id)
    return calculation


def _grade_calculation(spec: dict[str, Any] | None, submitted: str) -> GradeResult:
    if not submitted.strip():
        return GradeResult(
            verdict=int(Verdict.INCORRECT),
            score=0.0,
            detail="空答案",
        )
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
        expected = _finite(field.get("value"))
        if key is None or expected is None:
            return GradeResult(
                verdict=int(Verdict.NEEDS_JUDGE),
                score=None,
                detail="numeric field 缺少 key/value",
            )
        raw = data.get(str(key), data.get(field.get("label")))
        unit = str(field.get("unit") or "")
        got = parse_quantity(str(raw), unit) if type(raw) in (str, float, int) else None
        tolerance = _finite(field.get("tolerance", 0.0))
        if got is None or tolerance is None or tolerance < 0:
            return GradeResult(verdict=Verdict.NEEDS_JUDGE, score=None,
                               detail=f"无法核对字段 {key}，请确认算式和单位。")
        if abs(got - expected) <= tolerance + 1e-9:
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
