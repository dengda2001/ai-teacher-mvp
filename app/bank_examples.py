"""Recover review-only examples from the alternate worked-example templates."""

from app.ch23_source import Node, find_all, norm, raw_inline

_ANSWERS = {
    "steps", "solution", "worked-steps", "worked-solution", "worked-body",
    "worked-answer", "answer", "solution-heading",
}
_LABELS = {"eyebrow", "teaching-label", "worked-label", "example-heading", "question-source"}
_SKIP = {"style", "script", "button", "summary", "textarea", "annotation"}
_DIAGRAMS = {"svg", "img", "canvas", "video"}


def _split(card: Node):
    """Require a recognisable boundary. Unknown cards stay in the review queue."""
    children = [n for n in card.children if n.tag != "#text"]
    for i, node in enumerate(children):
        if _ANSWERS.intersection(node.cls().split()):
            return children[:i], children[i:]
        # A calculus example keeps all questions together, followed by all steps.
        if node.has_cls("question-parts") and i and children[i - 1].has_cls("question-body"):
            if any(n.has_cls("worked-steps") for n in find_all(node)):
                return children[:i], children[i:]
    # First force example has no steps wrapper. The second paragraph starts the solution.
    if (len(children) >= 6 and children[0].has_cls("worked-label")
            and children[1].tag == "h4" and children[2].tag == children[3].tag == "p"
            and children[4].has_cls("equation") and children[5].has_cls("equation")):
        return children[:3], children[3:]
    return [], []


def _render(nodes: list[Node], side: str, positions: dict[Node, int], visuals: list) -> str:
    def visit(n: Node) -> str:
        classes = set(n.cls().split())
        if n.tag in _SKIP or "hint" in classes or "worked-example" in classes:
            return ""
        if side == "question" and (_ANSWERS & classes or n.tag == "details"):
            return ""
        if n.tag in _DIAGRAMS or n.tag == "table":
            visuals.append(dict(side=side, tag=n.tag, element=positions[n]))
            if n.tag != "table":
                return " [diagram] "
        if n.tag == "math":
            for annotation in find_all(n, "annotation"):
                if annotation.get("encoding") == "application/x-tex":
                    return r"\(" + raw_inline(annotation) + r"\)"
        if n.tag == "#text":
            return n.text.replace("\n", " ")
        if n.tag in {"sub", "sup", "br"}:
            return raw_inline(n)
        if "fraction" in classes:
            parts = [c for c in n.children if c.has_cls("numerator") or c.has_cls("denominator")]
            if len(parts) == 2 and parts[0].has_cls("numerator") and parts[1].has_cls("denominator"):
                return f"({visit(parts[0])})/({visit(parts[1])})"
        text = "".join(visit(c) for c in n.children)
        if n.tag in {"td", "th"}:
            return text + " | "
        if n.tag in {"p", "li", "div", "tr", "h3", "h4"}:
            return text + "\n"
        return text

    lines = "\n".join(visit(n) for n in nodes if not _LABELS.intersection(n.cls().split()))
    return "\n".join(norm(line) for line in lines.splitlines() if line.strip())


def extract_examples(root: Node) -> list[dict]:
    """Use only when examples are absent in the export. Positions include text nodes."""
    positions = {node: index for index, node in enumerate(find_all(root), 1)}
    results = []
    for ordinal, card in enumerate(find_all(root, cls="worked-example"), 1):
        if card.tag not in {"article", "div"} or card.has_cls("quiz-card"):
            continue
        stem, solution = _split(card)
        visuals = []
        question = _render(stem, "question", positions, visuals)
        answer = _render(solution, "answer", positions, visuals)
        if question and answer:
            results.append(dict(anchor=f"worked-example-{ordinal}", source_index=positions[card],
                                question=question, answer=answer, visuals=visuals))
    return results
