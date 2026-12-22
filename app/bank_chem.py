"""Review-only candidates for the chemical equilibrium HTML template."""
from __future__ import annotations

import json
import re

from app.ch23_source import Dom, Node, find_all, find_first, norm, raw_inline, raw_text_plain


def _text(node: Node) -> str:
    if node.tag in {"details", "summary", "form", "button", "script", "style", "textarea"}:
        return ""
    if any(node.has_cls(c) for c in ("notes-label", "feedback", "number-chip", "hint")):
        return ""
    if node.tag in {"#text", "sub", "sup", "br"}:
        return raw_inline(node)
    body = "".join(_text(child) for child in node.children)
    if node.has_cls("denominator"):
        return f"/({body})"
    if node.tag in {"p", "h3", "h4", "div", "li", "td", "th", "label"}:
        return f" {body} "
    return body


def _solution(node: Node) -> str:
    details = find_first(node, tag="details", cls="solution")
    return norm("".join(_text(ch) for ch in details.children)) if details else ""


def _choice_key(root: Node) -> dict[str, dict]:
    # Parse only the literal JSON array. Never execute source scripts.
    for script in find_all(root, "script"):
        text = raw_text_plain(script)
        match = re.search(r"\bconst\s+quizData\s*=\s*\[", text)
        if not match:
            continue
        try:
            rows, _ = json.JSONDecoder().raw_decode(text, match.end() - 1)
        except json.JSONDecodeError:
            continue
        return {str(r["number"]): r for r in rows if isinstance(r, dict) and "number" in r}
    return {}


def extract_candidates(html: str) -> list[dict]:
    """Return unapproved practice items. Missing answers remain empty for review."""
    dom = Dom()
    dom.feed(html)
    dom.close()
    items: list[dict] = []
    anchors: set[str] = set()

    def add(anchor: str, kind: str, question: str, answer: str) -> None:
        if anchor in anchors:
            raise ValueError(f"Duplicate chemistry source anchor: {anchor}")
        anchors.add(anchor)
        items.append(dict(anchor=anchor, kind=kind, question=norm(question), answer=norm(answer)))

    for i, card in enumerate(find_all(dom.root, "article", "calc-card"), 1):
        # Inline exercises may refer back to the worked reaction.
        context = " ".join(_text(ch) for ch in card.children if ch.tag == "p")
        for j, exercise in enumerate(find_all(card, cls="quiz-inline"), 1):
            anchor = card.get("id") or f"calc-card-{i}"
            question = _text(exercise)
            reaction = context.partition(",")[0]
            if "⇌" not in question and "⇌" in reaction:
                question = f"{reaction}: {question}"
            add(f"{anchor}/quiz-inline-{j}", "numeric", question, _solution(exercise))

    for i, card in enumerate(find_all(dom.root, "article", "exam-card"), 1):
        stem = find_first(card, cls="sec-original") or card
        add(card.get("id") or f"exam-card-{i}", "mixed", _text(stem), _solution(card))

    key = _choice_key(dom.root)
    for i, card in enumerate(find_all(dom.root, "fieldset", "quiz-card"), 1):
        number = card.get("data-q")
        entry = key.get(number, {})
        question = [_text(find_first(card, "legend") or Node())]
        answer = ""
        for option in find_all(card, "label", "quiz-option"):
            control = find_first(option, "input")
            value = control.get("value") if control else None
            text = norm(_text(option))
            question.append(f"[{value}] {text}" if value else text)
            if value is not None and value == str(entry.get("correct")):
                answer = f"[{value}] {text} {entry.get('explanation', '')}"
        add(f"review-q{number}" if number else f"fieldset-{i}", "mc", " ".join(question), answer)
    return items
