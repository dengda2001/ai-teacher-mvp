"""从 ch23 源 HTML 解析结构化内容，供 extract 脚本和 seed 共用。

只做解析，不写数据库。DOM 用标准库 HTMLParser 实现，避免额外依赖。
"""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "data" / "source" / "ch23.html"

CHAPTER_CODE = "ch23-heating-effect-of-an-electric-current"
CHAPTER_TITLE = "Heating Effect of an Electric Current"
SUBJECT_CODE = "physics"
SUBJECT_NAME = "Physics"

VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


class Node:
    __slots__ = ("tag", "attrs", "children", "text")

    def __init__(self, tag: str = "", attrs: Iterable[tuple[str, str]] | None = None, text: str = ""):
        self.tag = tag
        self.attrs = dict(attrs or [])
        self.children: list[Node] = []
        self.text = text

    def cls(self) -> str:
        return self.attrs.get("class", "")

    def has_cls(self, name: str) -> bool:
        return name in self.cls().split()

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.attrs.get(key, default)


class Dom(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, [(k, v or "") for k, v in attrs])
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.stack[-1].children.append(Node(tag, [(k, v or "") for k, v in attrs]))

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(Node("#text", text=data))


def raw_inline(node: Node) -> str:
    """读取行内文本，并保留 <sub>/<sup> 语义（用 _{...}/^{...} 表示）。"""
    if node.tag == "#text":
        return node.text
    if node.tag == "br":
        return "\n"
    if node.tag == "sub":
        return "_{" + _compact(raw_text_plain(node)) + "}"
    if node.tag == "sup":
        return "^{" + _compact(raw_text_plain(node)) + "}"
    return "".join(raw_inline(ch) for ch in node.children)


def raw_text_plain(node: Node) -> str:
    """不含上下标标记的原始文本，用于标题/属性/搜索。"""
    if node.tag == "#text":
        return node.text
    if node.tag == "br":
        return "\n"
    return "".join(raw_text_plain(ch) for ch in node.children)


def _compact(s: str) -> str:
    return re.sub(r"\s+", "", s)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def inline_text(node: Node) -> str:
    """把行内文本规范化为单行可读文本。"""
    return norm(raw_inline(node))


def multiline_text(node: Node) -> str:
    """规范化文本但保留换行（br 产生的行边界）。"""
    lines = [norm(line) for line in raw_inline(node).split("\n")]
    return "\n".join(line for line in lines if line)


def find_all(node: Node, tag: str | None = None, cls: str | None = None) -> list[Node]:
    result: list[Node] = []
    for ch in node.children:
        if (tag is None or ch.tag == tag) and (cls is None or ch.has_cls(cls)):
            result.append(ch)
        result.extend(find_all(ch, tag=tag, cls=cls))
    return result


def find_first(node: Node, tag: str | None = None, cls: str | None = None) -> Node | None:
    for ch in node.children:
        if (tag is None or ch.tag == tag) and (cls is None or ch.has_cls(cls)):
            return ch
        got = find_first(ch, tag=tag, cls=cls)
        if got is not None:
            return got
    return None


def text_without(node: Node, skip_tag: str | None = None, skip_cls: str | None = None) -> str:
    """读 node 文本，但跳过指定子节点（例如 h3 里的 q-number span）。"""
    parts: list[str] = []

    def walk(cur: Node) -> None:
        for ch in cur.children:
            if ch.tag == "#text":
                parts.append(ch.text)
                continue
            if ch.tag in ("script", "style", "svg"):
                continue
            if skip_tag and ch.tag == skip_tag:
                continue
            if skip_cls and ch.has_cls(skip_cls):
                continue
            if ch.tag == "br":
                parts.append(" ")
                continue
            walk(ch)

    walk(node)
    return norm("".join(parts))


def _table_block(table: Node) -> dict[str, Any]:
    caption_node = find_first(table, "caption")
    caption = inline_text(caption_node) if caption_node is not None else ""
    headers: list[str] = []
    rows: list[list[str]] = []
    thead = find_first(table, "thead")
    if thead is not None:
        headers = [inline_text(th) for th in find_first(thead, "tr").children if th.tag == "th"] if find_first(thead, "tr") else []
    body = find_first(table, "tbody") or table
    for tr in find_all(body, "tr"):
        cells = [inline_text(c) for c in tr.children if c.tag in ("td", "th")]
        if cells:
            rows.append(cells)
    return {"type": "table", "caption": caption, "headers": headers, "rows": rows}


def _equation_block(node: Node) -> dict[str, Any]:
    strong = None
    for ch in node.children:
        if ch.tag in ("strong", "b"):
            strong = ch
            break
    title = inline_text(strong) if strong is not None else ""
    span_children = [ch for ch in node.children if ch.tag == "span"]
    if span_children:
        lines = [inline_text(sp) for sp in span_children]
        lines = [line for line in lines if line]
    else:
        raw = multiline_text(node)
        lines = [line for line in raw.split("\n") if line]
        if title and lines and lines[0] == title:
            lines = lines[1:]
        elif title and lines and lines[0].startswith(title):
            first = lines[0][len(title):].strip()
            lines = ([first] if first else []) + lines[1:]
    return {"type": "equation", "title": title, "items": lines}


def _collect_blocks(node: Node, out: list[dict[str, Any]]) -> None:
    skip_classes = {"worked", "quiz-card", "practice-pair", "solution", "print-working", "worked-answer"}
    for ch in node.children:
        tag = ch.tag
        classes = set(ch.cls().split())
        if tag in ("#text", "script", "style", "svg", "figure"):
            continue
        if classes & skip_classes:
            continue
        if tag == "article":
            # 例题/练习题在单独的提取函数里处理；讲义块不包含它们。
            continue
        if tag == "details":
            # 只保留 teaching 里的可选扩展，不把答案 details 混入讲义。
            if "extension" in classes:
                summary = find_first(ch, "summary")
                title = inline_text(summary) if summary is not None else ""
                body_ps = [inline_text(p) for p in find_all(ch, "p")]
                body = " ".join(p for p in body_ps if p)
                if title or body:
                    out.append({"type": "note", "text": (f"{title}: {body}" if title and body else title or body)})
            continue

        if "eyebrow" in classes:
            text = inline_text(ch)
            if text:
                out.append({"type": "eyebrow", "text": text})
        elif tag in ("h1", "h2", "h3", "h4"):
            text = inline_text(ch)
            if text:
                out.append({"type": "heading", "text": text})
        elif tag == "p":
            if "pair-label" in classes:
                continue
            text = inline_text(ch)
            if not text:
                continue
            kind = "note" if ("formula-note" in classes or "safety" in classes or "caption" in classes) else "p"
            out.append({"type": kind, "text": text})
        elif tag in ("ul", "ol"):
            items = [inline_text(li) for li in ch.children if li.tag == "li"]
            items = [item for item in items if item]
            if items:
                out.append({"type": "list", "ordered": tag == "ol", "items": items})
        elif tag == "div" and "equation" in classes:
            block = _equation_block(ch)
            if block["items"] or block["title"]:
                out.append(block)
        elif tag == "table":
            out.append(_table_block(ch))
        elif tag == "div" and "callout" in classes:
            text = inline_text(ch)
            if text:
                out.append({"type": "note", "text": text})
        else:
            _collect_blocks(ch, out)


def _parse_worked_example(article: Node, anchor: str) -> dict[str, Any]:
    label_node = find_first(article, cls="worked-label")
    label = inline_text(label_node) if label_node is not None else ""
    match = re.search(r"(\d+)", label)
    number = int(match.group(1)) if match else 0
    title_node = find_first(article, "h3")
    title = inline_text(title_node) if title_node is not None else ""
    question_node = find_first(article, cls="worked-question")
    question = inline_text(question_node) if question_node is not None else ""
    answer_node = find_first(article, cls="worked-answer")
    steps: list[str] = []
    if answer_node is not None:
        steps = [inline_text(p) for p in find_all(answer_node, "p")]
        steps = [step for step in steps if step]
    return {
        "anchor": anchor,
        "number": number,
        "label": label,
        "title": title,
        "question": question,
        "answer": "\n".join(steps),
        "steps": steps,
    }


def _parse_question(article: Node, anchor: str) -> dict[str, Any]:
    number_node = find_first(article, cls="q-number")
    number = int(norm(raw_text_plain(number_node))) if number_node is not None else 0
    title_node = find_first(article, "h3")
    title = text_without(title_node, skip_tag="span", skip_cls="q-number") if title_node is not None else ""
    # 题干 = quiz-card 中、details/solution 之前的所有普通段落（含 question-context，排除 source-note）。
    question_parts: list[str] = []
    source_note = ""
    solution = None
    for details in find_all(article, "details"):
        if details.has_cls("solution"):
            solution = details
            break
    for p in find_all(article, "p"):
        if solution is not None and _contains(solution, p):
            continue
        if p.has_cls("source-note"):
            source_note = inline_text(p)
            continue
        text = inline_text(p)
        if text:
            question_parts.append(text)
    steps: list[str] = []
    if solution is not None:
        body = find_first(solution, cls="details-body") or solution
        steps = [inline_text(p) for p in find_all(body, "p")]
        steps = [step for step in steps if step]
    return {
        "anchor": anchor,
        "number": number,
        "title": title,
        "question": "\n".join(question_parts),
        "answer": "\n".join(steps),
        "steps": steps,
        "source_note": source_note,
    }


def _contains(root: Node, target: Node) -> bool:
    """root 子树中是否包含 target（按对象身份）。"""
    if root is target:
        return True
    return any(_contains(ch, target) for ch in root.children)


def _parse_visuals(dom: Dom) -> list[dict[str, Any]]:
    visuals: list[dict[str, Any]] = []
    index = 0
    per_anchor: dict[str, int] = {}
    for sec in find_all(dom.root, "section"):
        anchor = sec.attrs.get("id") or ""
        if not anchor:
            continue
        for fig in find_all(sec, "figure"):
            index += 1
            svg = find_first(fig, "svg")
            title_node = find_first(svg, "title") if svg is not None else None
            desc_node = find_first(svg, "desc") if svg is not None else None
            cap_node = find_first(fig, "figcaption")
            title = inline_text(title_node) if title_node is not None else ""
            desc = inline_text(desc_node) if desc_node is not None else ""
            caption = inline_text(cap_node) if cap_node is not None else ""
            ext = "html" if fig.has_cls("diagram") else "svg"
            path = f"assets/{CHAPTER_CODE}_{index}_svg.{ext}"
            description = caption or title
            if desc and desc not in description:
                description = f"{description} {desc}".strip()
            per_anchor[anchor] = per_anchor.get(anchor, 0) + 1
            visuals.append(
                {
                    "anchor": anchor,
                    "index": index,
                    "ordinal": per_anchor[anchor],
                    "kind": 1 if ext == "html" else 0,
                    "renderer": "html" if ext == "html" else "svg",
                    "title": title,
                    "description": description,
                    "path": path,
                }
            )
    return visuals


def parse_ch23(path: Path | str = SRC) -> dict[str, Any]:
    """解析源 HTML，返回 sections/visuals/examples/questions。"""
    html = Path(path).read_text(encoding="utf-8", errors="replace")
    dom = Dom()
    dom.feed(html)

    sections: list[dict[str, Any]] = []
    for ordinal, sec in enumerate(find_all(dom.root, "section"), start=1):
        classes = set(sec.cls().split())
        if "section" not in classes and "formula-sheet" not in classes:
            continue
        anchor = sec.attrs.get("id")
        if not anchor:
            continue
        title_node = find_first(sec, "h2")
        title = inline_text(title_node) if title_node is not None else ""
        eyebrow_node = find_first(sec, cls="eyebrow")
        eyebrow = inline_text(eyebrow_node) if eyebrow_node is not None else ""
        blocks: list[dict[str, Any]] = []
        _collect_blocks(sec, blocks)
        sections.append(
            {
                "anchor": anchor,
                "ordinal": len(sections) + 1,
                "title": title,
                "eyebrow": eyebrow,
                "is_teachable": 0 if anchor == "formula-sheet" else 1,
                "blocks": blocks,
            }
        )

    # 清理 block 中重复的 eyebrow/heading：section-heading 已包含它们；
    # 如果 _collect_blocks 收集了 page 级元素（例如 sec 的直接子节点）则保持原顺序。
    examples: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    for sec in find_all(dom.root, "section"):
        anchor = sec.attrs.get("id") or ""
        if not anchor:
            continue
        for art in find_all(sec, "article"):
            classes = set(art.cls().split())
            if "worked" in classes:
                examples.append(_parse_worked_example(art, anchor))
            elif "quiz-card" in classes:
                questions.append(_parse_question(art, anchor))

    return {
        "chapter": {
            "code": CHAPTER_CODE,
            "title": CHAPTER_TITLE,
            "subject_code": SUBJECT_CODE,
            "subject_name": SUBJECT_NAME,
            "rel_path": "data/source/ch23.html",
        },
        "sections": sections,
        "visuals": _parse_visuals(dom),
        "examples": examples,
        "questions": questions,
    }


def lesson_blocks_json(parsed: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """生成兼容旧版 lesson_struct.json 的 {anchor: [block, ...]} 结构。"""
    return {section["anchor"]: section["blocks"] for section in parsed["sections"]}
