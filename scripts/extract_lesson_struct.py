"""按教材源 HTML 抽取「讲义结构化块」，供前端按原格式渲染。

背景：ch23.sqlite 的 lesson_block.text 是压平后的纯文本（丢掉了列表/公式/表格/分段）。
本脚本从 data/source/ch23.html 解析每个 <section id="anchor">，产出
data/lesson_struct.json：{ anchor: [block, ...] }，block.type ∈
eyebrow / heading / p / list / equation / table / note。

不改数据库；只是新增一份结构化讲义，后端 explain 时附带返回。

用法：
    python3 scripts/extract_lesson_struct.py
"""
from __future__ import annotations

import json
import os
import re
import sys
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "source", "ch23.html")
OUT = os.path.join(ROOT, "data", "lesson_struct.json")

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr"}


class Node:
    __slots__ = ("tag", "attrs", "children", "text")

    def __init__(self, tag: str = "", attrs=None, text: str = ""):
        self.tag = tag
        self.attrs = dict(attrs or [])
        self.children: list[Node] = []
        self.text = text

    def cls(self) -> str:
        return self.attrs.get("class", "")


class Dom(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        # 文本作为有序子节点保存，保证与行内元素（<i> 等）顺序一致
        self.stack[-1].children.append(Node("#text", text=data))


def raw_text(node: Node) -> str:
    if node.tag == "#text":
        return node.text
    if node.tag == "br":
        return "\n"
    return "".join(raw_text(ch) for ch in node.children)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def find_all(node: Node, tag: str):
    for ch in node.children:
        if ch.tag == tag:
            yield ch
        yield from find_all(ch, tag)


def find_first(node: Node, tag: str):
    for ch in node.children:
        if ch.tag == tag:
            return ch
        got = find_first(ch, tag)
        if got is not None:
            return got
    return None


def table_block(table: Node) -> dict:
    cap_node = find_first(table, "caption")
    caption = norm(raw_text(cap_node)) if cap_node is not None else ""
    headers: list[str] = []
    rows: list[list[str]] = []
    thead = find_first(table, "thead")
    if thead is not None:
        headers = [norm(raw_text(th)) for th in find_all(thead, "th")]
    body = find_first(table, "tbody") or table
    for tr in find_all(body, "tr"):
        cells = [norm(raw_text(c)) for c in tr.children if c.tag in ("td", "th")]
        if cells:
            rows.append(cells)
    return {"type": "table", "caption": caption, "headers": headers, "rows": rows}


SKIP = {"script", "style", "figure", "details", "article", "svg"}


def collect(node: Node, out: list[dict]):
    for ch in node.children:
        tag = ch.tag
        cls = ch.cls()
        if tag == "#text" or tag in SKIP:
            continue
        if "eyebrow" in cls:
            t = norm(raw_text(ch))
            if t:
                out.append({"type": "eyebrow", "text": t})
        elif tag in ("h1", "h2", "h3", "h4"):
            t = norm(raw_text(ch))
            if t:
                out.append({"type": "heading", "text": t})
        elif tag == "p":
            t = norm(raw_text(ch))
            if not t:
                continue
            kind = "note" if "formula-note" in cls or "caption" in cls else "p"
            out.append({"type": kind, "text": t})
        elif tag in ("ul", "ol"):
            items = [norm(raw_text(li)) for li in ch.children if li.tag == "li"]
            items = [x for x in items if x]
            if items:
                out.append({"type": "list", "ordered": tag == "ol", "items": items})
        elif tag == "div" and "equation" in cls:
            raw = raw_text(ch)
            if "\n" in raw:
                items = [norm(x) for x in raw.split("\n") if norm(x)]
            else:
                items = [norm(raw_text(sp)) for sp in ch.children if sp.tag in ("span", "div")]
                items = [s for s in items if s] or ([norm(raw)] if norm(raw) else [])
            if items:
                out.append({"type": "equation", "items": items})
        elif tag == "table":
            out.append(table_block(ch))
        elif tag == "div" and "callout" in cls:
            t = norm(raw_text(ch))
            if t:
                out.append({"type": "note", "text": t})
        else:
            collect(ch, out)


def main() -> int:
    if not os.path.exists(SRC):
        print(f"missing source: {SRC}", file=sys.stderr)
        return 1
    html = open(SRC, encoding="utf-8", errors="replace").read()
    dom = Dom()
    dom.feed(html)

    sections: dict[str, list[dict]] = {}
    for sec in find_all(dom.root, "section"):
        if "section" not in sec.cls():
            continue
        anchor = sec.attrs.get("id")
        if not anchor:
            continue
        blocks: list[dict] = []
        collect(sec, blocks)
        sections[anchor] = blocks

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(sections, f, ensure_ascii=False, indent=2)

    for anchor, blocks in sections.items():
        counts: dict[str, int] = {}
        for b in blocks:
            counts[b["type"]] = counts.get(b["type"], 0) + 1
        print(f"{anchor:10s} blocks={len(blocks):2d} {counts}")
    print(f"\nwrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
