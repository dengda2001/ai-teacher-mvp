"""Offline review candidates from maths chapters missing in the quiz-card export."""

from html.parser import HTMLParser


class _MathsCards(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dict[str, str]] = []
        self.anchor = ""
        self.seen: set[str] = set()
        self.question: list[str] = []
        self.answer: list[str] = []
        self.target: list[str] | None = None
        self.skip = ""
        self.math = False
        self.tex = False
        self.closers: list[tuple[str, str]] = []

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        attr = dict(attrs)
        classes = set((attr.get("class") or "").split())
        if tag == "article":
            if self.anchor:
                raise ValueError(f"Nested article at {self.anchor}")
            if not classes.intersection({"question", "practice-question"}):
                return
            if classes.intersection({"quiz-card", "worked-example", "worked"}):
                return
            anchor = attr.get("id")
            if not anchor or anchor in self.seen:
                raise ValueError(f"Missing or duplicate maths card id: {anchor!r}")
            self.seen.add(anchor)
            self.anchor = anchor
            self.question, self.answer = [], []
            self.target = self.question
            return
        if not self.anchor:
            return
        if tag == "details":
            self.target = self.answer if "solution" in classes else None
        if self.target is None:
            return
        if tag in {"summary", "style", "script", "svg", "button"}:
            if tag == "svg":
                self.target.append("[diagram]")
            self.skip = tag
        elif tag == "math":
            self.math = True
        elif tag == "annotation" and attr.get("encoding") == "application/x-tex":
            self.tex = True
        elif not self.math:
            if "numerator" in classes:
                self.target.append("(")
                self.closers.append((tag, ")/"))
            elif "denominator" in classes:
                self.target.append("(")
                self.closers.append((tag, ")"))
            elif "overline" in classes:
                self.target.append("overline(")
                self.closers.append((tag, ")"))
            elif tag in {"sup", "sub"}:
                self.target.append("^(" if tag == "sup" else "_(")
                self.closers.append((tag, ")"))
            elif tag == "span":
                self.closers.append((tag, " " if "q-number" in classes else ""))
            elif tag in {"p", "div", "br", "li", "tr", "td", "h3", "h4"}:
                self.target.append(" ")

    def handle_data(self, data):
        if self.target is not None and not self.skip and (not self.math or self.tex):
            self.target.append(data)

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip:
                self.skip = ""
            return
        if not self.anchor:
            return
        if tag == "article":
            self.rows.append({
                "anchor": self.anchor,
                "question": " ".join("".join(self.question).split()),
                "answer": " ".join("".join(self.answer).split()),
                "kind": "unclassified",
            })
            self.anchor = ""
            self.target = None
            self.closers.clear()
        elif tag == "details":
            self.target = None  # Never append solution-adjacent text to the question.
        elif tag == "math":
            self.math = False
        elif tag == "annotation":
            self.tex = False
        elif self.target is not None and tag in {"h3", "h4", "p", "div", "li", "td"}:
            self.target.append(" ")
        elif self.target is not None and self.closers and self.closers[-1][0] == tag:
            self.target.append(self.closers.pop()[1])


def extract_candidates(html: str) -> list[dict[str, str]]:
    """Only for zero-question maths exports. All rows require source review."""
    parser = _MathsCards()
    parser.feed(html)
    parser.close()
    if parser.anchor:
        raise ValueError(f"Unclosed maths card: {parser.anchor}")
    return parser.rows
