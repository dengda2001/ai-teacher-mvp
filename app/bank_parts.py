"""Offline suggestions for reviewers. Keep the source question and answer alongside them."""
from __future__ import annotations

import re

from infra.item_rules import rules


def _part(prompt: str, kind: str, rubric: str, reference: str = "") -> dict:
    return dict(prompt=prompt, kind=kind, rubric=rubric, reference=reference, needs_review=True)


def _curated(q: dict, stem: str, answer: str) -> list[dict]:
    rule = rules("parts").get(q.get("id"))
    if not rule or not all(m in stem for m in rule["markers"]):
        return []
    steps = q.get("steps") or []
    checks = rule["checks"]
    if any("steps" in part for part in rule["parts"]):
        if len(steps) != len(checks) or not all(c in s and s in answer for c, s in zip(checks, steps)):
            return []
    elif not all(c in answer for c in checks):
        return []
    result = []
    for part in rule["parts"]:
        if "steps" in part:
            ref = " ".join(steps[i] for i in part["steps"])
        elif "sentence_marker" in part:
            start = answer.index(part["sentence_marker"])
            ref = answer[answer.rfind(".", 0, start) + 1:].strip()
        else:
            ref = part["reference"]
        result.append(_part(part["prompt"], part["kind"], part["rubric"], ref))
    return result


def _labelled(text: str) -> tuple[str, list[str], list[str]]:
    # Require an ordered series. Do not infer separate tasks from punctuation
    # alone (decimal points, formulae, workbook citations and figure labels).
    matches = list(re.finditer(r"\(([a-h]|i{1,3}|iv|v|vi{1,3})\)", text))
    labels = [m[1] for m in matches]
    if len(labels) < 2 or labels not in (
        list("abcdefgh")[:len(labels)], "i ii iii iv v vi vii viii".split()[:len(labels)]
    ):
        return "", [], []
    parts = [text[m.end():n.start()].strip() for m, n in zip(matches, matches[1:])]
    parts.append(text[matches[-1].end():].strip())
    if not all(parts) or any(part.startswith(("+", "=", "−", "*", "/")) for part in parts):
        return "", [], []
    return text[:matches[0].start()].strip(), labels, parts


def propose_parts(q: dict) -> list[dict]:
    """Propose review-only parts. Never mutate q or assign marks."""
    stem, answer = q.get("question") or "", q.get("answer") or ""
    curated = _curated(q, stem, answer)
    if curated:
        return curated

    context, labels, prompts = _labelled(stem)
    if labels:
        _, keys, references = _labelled(answer)
        if labels == keys:
            return [
                _part(f"{context} ({label}) {prompt}".strip(), "unclassified",
                      "按同编号参考解核对本问结论及所需推导。先复核公式、图示和跨问依赖。", reference)
                for label, prompt, reference in zip(labels, prompts, references)
            ]

    if re.search(r"\b(draw|plot|sketch|construct)\b", stem, re.I):
        return [_part(stem, "drawing", "需人工核对图形与文字要求，不能以数值或文字代替作图。", answer)]
    return [_part(stem, q.get("kind") or "unclassified",
                  "尚未逐问对齐。人工核对原题、参考答案、题型及评分点后再使用。", answer)]
