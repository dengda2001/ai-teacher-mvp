"""Combine deterministic calculation marks with one judgment per written part."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any

from domain.enums import Verdict
from runtime.teaching.contracts import GradeResult
from runtime.teaching.prompts import read_prompt

from .gateway import LLMGateway
from .types import LLMError, LLMRequest


def _judge(gateway: LLMGateway, stem: str, parts: list[dict], trace_id: str | None) -> dict:
    system = read_prompt("feedback/mixed.md")
    request = LLMRequest(
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(
                {"stem": stem, "written": parts}, ensure_ascii=False)},
        ],
        temperature=0,
        max_tokens=1024,
        metadata={"purpose": "judge", "trace_id": trace_id,
                  "prompt_hash": hashlib.sha256(system.encode()).hexdigest()[:12]},
    )
    try:
        data, _ = gateway.complete_json(request)
    except LLMError:
        return {}
    return data if isinstance(data, dict) else {}


def grade_mixed(
    item: dict[str, Any], spec: dict, submitted: str, calculation: GradeResult,
    gateway: LLMGateway | None, trace_id: str | None,
) -> GradeResult:
    written = spec["written"]
    if not isinstance(written, list) or not all(
        isinstance(part, dict) and all(isinstance(part.get(k), str) and part[k].strip()
                                      for k in ("key", "label", "rubric"))
        and isinstance(part.get("distinct_group", ""), str)
        for part in written
    ) or len({part["key"] for part in written}) != len(written):
        return GradeResult(int(Verdict.NEEDS_JUDGE), None, "文字小问配置有误，待复核")
    try:
        answers = json.loads(submitted)
    except json.JSONDecodeError:
        answers = {}
    if not isinstance(answers, dict):
        answers = {}

    marks = grade_written(item, written, answers, gateway, trace_id, legacy=True)
    marks[None] = (calculation.score, "数值正确" if calculation.score == 1 else calculation.detail)
    parts = [(None, "计算", 1)] + [(p["key"], p["label"], 1) for p in written]
    return combine(parts, marks)


def grade_written(item: dict, written: list[dict], answers: dict,
                  gateway: LLMGateway | None, trace_id: str | None, *, legacy: bool = False) -> dict:
    pending = []
    marks = {}
    seen = set()
    for part in written:
        key = part["key"]
        raw = answers.get(key)
        answer = raw.strip() if isinstance(raw, str) else ""
        normalized = re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", answer).casefold())
        group = part.get("distinct_group")
        if not normalized:
            marks[key] = (0.0, "未作答")
        elif group and (group, normalized) in seen:
            marks[key] = (0.0, "回答重复，请给出不同内容")
        else:
            if group:
                seen.add((group, normalized))
            pending.append({**part, "student_answer": answer})

    results = _judge(gateway, item.get("stem", ""), pending, trace_id) if gateway and pending else {}
    scores = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}
    for part in pending:
        key = part["key"]
        result = results.get(key)
        marks[key] = (None, "仅评计算，解释待复核" if legacy and gateway is None else "解释待复核")
        if isinstance(result, dict):
            score = scores.get(str(result.get("verdict")))
            detail = result.get("detail")
            if score is not None and isinstance(detail, str) and detail.strip():
                marks[key] = (score, detail.strip())

    return marks


def combine(parts: list[tuple], marks: dict) -> GradeResult:
    details = []
    for key, label, weight in parts:
        score, reason = marks[key]
        mark = "待复核" if score is None else f"{score * weight:g}/{weight:g}"
        details.append(f"{label}（{mark}）{reason}")
    detail = "；".join(details)
    if any(score is None for score, _ in marks.values()):
        return GradeResult(int(Verdict.NEEDS_JUDGE), None, detail)
    earned = sum(marks[key][0] * weight for key, _, weight in parts)
    total = earned / sum(weight for _, _, weight in parts)
    verdict = Verdict.CORRECT if total == 1 else Verdict.INCORRECT if total == 0 else Verdict.PARTIAL
    return GradeResult(int(verdict), total, detail)
