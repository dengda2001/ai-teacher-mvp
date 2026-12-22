"""Evidence-backed review suggestions only. No scores or publication decisions."""
from __future__ import annotations

import re

from app.bank_numeric import audit_numeric

_VISUAL = re.compile(r"\b(draw|plot|construct|sketch|diagram)\b", re.I)
_LABEL = re.compile(r"\((?:[a-h]|i{1,3}|iv|vi{0,3}|\d+)\)")


def _find_evidence(text: str, evidence: str, start: int = 0) -> re.Match | None:
    # A clipped number or word is not verbatim evidence.
    return re.compile(r"(?<!\w)" + re.escape(evidence) + r"(?!\w)").search(text, start)


def _criterion(step: str) -> str:
    if re.search(r"formula:", step, re.I):
        return "核对所用公式、变量含义与适用条件"
    if "=" in step:
        return "核对等式中的数量关系与推导，接受等价写法"
    return "核对以下要点，接受意思相同的表述"


def propose_rubric(q: dict, parts: list[dict], numeric: dict) -> list[dict]:
    """Use only explicit part references and verbatim source evidence."""
    answer = (q.get("answer") or "").strip()
    stem = (q.get("question") or "").strip()
    if (not answer or not stem or not parts or numeric.get("flags")
            or q.get("has_answer") is False or _VISUAL.search(stem)
            or "[diagram]" in answer.lower()):
        return []
    if len(parts) == 1 and (q.get("kind") == "mixed" or (q.get("sub_parts") or 0) > 1
                            or len(_LABEL.findall(stem)) > 1):
        return []

    # Curated references may join adjacent source steps with extra spaces.
    source = " ".join(answer.split())
    cursor = 0
    references = []
    for part in parts:
        ref = (part.get("reference") or "").strip()
        key = " ".join(ref.split())
        match = _find_evidence(source, key, cursor)
        if not key or not match:
            return []
        cursor = match.end()
        references.append(ref)

    points = []
    for index, (part, ref) in enumerate(zip(parts, references), 1):
        if part.get("kind") == "drawing" or _VISUAL.search(part.get("prompt") or ""):
            continue
        steps = [s.strip() for s in q.get("steps") or []
                 if isinstance(s, str) and s.strip() and _find_evidence(ref, s.strip()) and _find_evidence(answer, s.strip())
                 and sum(1 for r in references if _find_evidence(r, s.strip())) == 1]
        source_method = "solution_step" if steps else "part_reference"
        if not steps and len(parts) > 1 and ref in answer:
            steps = [ref]
        for step in dict.fromkeys(steps):
            if len(step) > 300 or _VISUAL.search(step):
                continue
            method = source_method
            criterion = _criterion(step)
            # Never associate values with subquestions by their position.
            checks = audit_numeric({"answer": step}, None)["checks"]
            if any(c["status"] != "consistent" for c in checks):
                continue
            values = numeric.get("values") or []
            if len(checks) == 1 and part.get("kind") == "numeric":
                check = checks[0]
                matches = [v for v in values if v["value"] == check["reported"]
                           and v["unit"] == check["unit"]
                           and (v.get("field") == check["field"] if v.get("field")
                                else len(parts) == len(values) == 1)]
                # The full answer audit may miss equations followed by prose.
                if check["field"] and any(v.get("field") == check["field"]
                                          and v not in matches for v in values):
                    return []
                if len(matches) == 1:
                    method = "numeric_rule"
                    criterion = "核对计算结果及单位" if check["unit"] else "核对计算结果"
            points.append(dict(part=index, criterion=f"{criterion}（参考解：{step}）",
                               evidence=step, method=method))
    return points
