"""Structure-preserving source units for textbook HTML.

T43.1 foundation. This module is deliberately read-only and static: it parses
HTML with the standard library, never executes scripts, and never writes to
the teaching database or the review snapshot.

The output is a side-path structure snapshot ("source-units-v1"): ordered units
with stable structure paths, source locators, hierarchy, explicit references,
and locatable diagnostics. Legacy payloads (flat lesson blocks, lesson_struct
blocks, review snapshot exports) remain readable and are aligned separately.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import unquote

SCHEMA = "source-units-v1"
ALIGN_SCHEMA = "source-align-v1"

VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}

SKIP_TAGS = {
    "script", "style", "head", "meta", "link", "title", "noscript", "template",
    "nav", "aside", "footer", "input", "textarea", "select", "option", "button",
    "summary", "dialog",
}

SKIP_CLASS_TOKENS = {
    "print-working", "print-only", "answer-check", "answer-inputs", "feedback",
    "quiz-feedback", "summary-hint", "step-dot", "q-number", "worked-label",
    "teaching-label", "question-source", "source-note", "pair-label", "pill",
    "button-row", "actions", "menu-button", "backdrop", "no-print", "skip",
    "sr-only", "visually-hidden", "icon", "outcomes", "definition-mark",
}

SKIP_ATTRS = {"hidden", "aria-hidden"}

BLOCK_TAGS = {
    "p", "div", "ul", "ol", "table", "figure", "section", "article", "details",
    "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "fieldset", "pre", "hr",
    "form", "dl", "canvas", "video", "audio", "iframe", "object", "embed", "svg",
    "img", "picture", "main", "header",
}

CONTAINER_KINDS = {
    "section", "list", "block", "experiment", "example", "question", "solution",
}

KNOWN_TAGS = {
    "html", "head", "body", "main", "section", "article", "aside", "header",
    "footer", "nav", "div", "span", "p", "br", "hr", "a", "img", "picture",
    "source", "figure", "figcaption", "svg", "path", "g", "circle", "rect",
    "line", "polygon", "polyline", "text", "tspan", "defs", "pattern", "marker",
    "title", "desc", "use", "clipPath", "linearGradient", "radialGradient",
    "stop", "ellipse", "h1", "h2", "h3", "h4", "h5", "h6", "strong", "b",
    "em", "i", "u", "s", "sub", "sup", "small", "mark", "code", "kbd", "samp",
    "var", "abbr", "time", "q", "cite", "blockquote", "pre", "ul", "ol", "li",
    "dl", "dt", "dd", "table", "caption", "thead", "tbody", "tfoot", "tr",
    "th", "td", "colgroup", "col", "details", "summary", "label", "form",
    "fieldset", "legend", "input", "textarea", "select", "option", "button",
    "output", "canvas", "video", "audio", "source", "track", "iframe", "object",
    "embed", "param", "math", "mrow", "mi", "mn", "mo", "msup", "msub", "msubsup",
    "mfrac", "msqrt", "mroot", "mtext", "mspace", "semantics", "annotation",
    "meta", "link", "style", "script", "noscript", "template", "base", "title",
    "head", "html", "body", "dialog", "wbr", "area", "map", "center", "font",
}

CONTAINER_TEXT_KINDS = CONTAINER_KINDS

GENERIC_CLASSES = {"card", "block", "grid", "cols-2", "compact", "section", "section-heading", "teaching-section"}

# Semantic class tokens are a data-driven vocabulary shared by the textbook templates.
SOLUTION_CLASSES = {"solution", "worked-answer", "worked-steps", "answer-details", "worked-solution"}
EXAMPLE_CLASSES = {"worked", "worked-example", "worked-card", "example-card"}
EXAMPLE_LABEL_CLASSES = {"worked-label", "teaching-label", "calculation-title", "worked-title"}
EXAMPLE_LABEL_PATTERN = re.compile(r"^\s*(worked\s+example|example\b)", re.I)
QUESTION_CLASSES = {"quiz-card", "practice-question", "paper-question", "workbook-question", "question-card", "quiz-inline"}
QUESTION_DIV_CLASSES = {"quiz-card", "practice-question", "question-card", "exam-question", "quiz-inline"}
MEDIA_TAGS = {"svg", "img", "picture", "canvas", "video", "audio", "iframe", "object", "embed"}

_DASHES = {"−": "-", "–": "-", "—": "-", "’": "'", "‘": "'", "“": '"', "”": '"'}


class Element:
    __slots__ = ("tag", "attrs", "children", "text", "line", "column", "parent", "order", "path")

    def __init__(
        self,
        tag: str,
        attrs: Iterable[tuple[str, str]] | dict[str, str] | None = None,
        *,
        text: str = "",
        line: int = 0,
        column: int = 0,
        parent: Element | None = None,
    ) -> None:
        self.tag = tag
        self.attrs = dict(attrs or [])
        self.children: list[Element] = []
        self.text = text
        self.line = line
        self.column = column
        self.parent = parent
        self.order = 0
        self.path = ""

    def classes(self) -> list[str]:
        return self.attrs.get("class", "").split()

    def class_set(self) -> set[str]:
        return set(self.classes())

    def has_cls(self, token: str) -> bool:
        return token in self.class_set()

    def get(self, key: str, default: str | None = None) -> str | None:
        return self.attrs.get(key, default)


class _Dom(HTMLParser):
    """DOM builder mirroring app.ch23_source.Dom so element indices agree."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element("#root")
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line, offset = self.getpos()
        parent = self.stack[-1]
        node = Element(tag, [(k, v or "") for k, v in attrs], line=line, column=offset + 1, parent=parent)
        parent.children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        line, offset = self.getpos()
        parent = self.stack[-1]
        parent.children.append(Element(tag, [(k, v or "") for k, v in attrs], line=line, column=offset + 1, parent=parent))

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data: str) -> None:
        if not data:
            return
        line, offset = self.getpos()
        parent = self.stack[-1]
        parent.children.append(Element("#text", text=data, line=line, column=offset + 1, parent=parent))


def _index_nodes(root: Element) -> int:
    """Assign 1-based pre-order indices to every node (including text), like find_all."""
    counter = 0

    def walk(node: Element) -> None:
        nonlocal counter
        for child in node.children:
            counter += 1
            child.order = counter
            if child.tag == "#text":
                continue
            siblings = [
                sib for sib in (node.children if node is not root else root.children)
                if sib.tag != "#text" and sib.tag == child.tag
            ]
            index = next(i for i, sib in enumerate(siblings, 1) if sib is child)
            prefix = node.path if node is not root else ""
            anchor = f"#{child.attrs['id']}" if child.attrs.get("id") else ""
            child.path = f"{prefix}/{child.tag}{anchor}[{index}]"
            walk(child)

    walk(root)
    return counter


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", value)


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _is_skipped(el: Element) -> bool:
    if el.tag == "#text":
        return True
    if el.tag in SKIP_TAGS:
        return True
    for attr in SKIP_ATTRS:
        if attr in el.attrs:
            return True
    if el.attrs.get("aria-hidden", "").lower() == "true":
        return True
    return bool(set(el.classes()) & SKIP_CLASS_TOKENS)


def _render_inline(node: Element, *, skip: set[int] | None = None) -> str:
    if skip and id(node) in skip:
        return ""
    if node.tag == "#text":
        return node.text
    if node.tag == "br":
        return "\n"
    if node.tag in {"script", "style", "svg", "button", "input", "textarea", "select", "option", "summary"}:
        return ""
    if node.tag in {"sub", "sup"}:
        marker = "_" if node.tag == "sub" else "^"
        return f"{marker}{{{_compact(_render_plain(node))}}}"
    if node.tag == "math":
        for annotation in _iter_descendants(node, "annotation"):
            if annotation.get("encoding") == "application/x-tex":
                return r"\(" + _norm(_render_plain(annotation)) + r"\)"
        return _render_plain(node)
    classes = node.class_set()
    if "fraction" in classes:
        num = next((c for c in node.children if c.tag != "#text" and c.has_cls("numerator")), None)
        den = next((c for c in node.children if c.tag != "#text" and c.has_cls("denominator")), None)
        if num is not None and den is not None:
            return f"({_render_inline(num, skip=skip)})/({_render_inline(den, skip=skip)})"
    return "".join(_render_inline(child, skip=skip) for child in node.children)


def _render_plain(node: Element) -> str:
    if node.tag == "#text":
        return node.text
    if node.tag == "br":
        return "\n"
    if node.tag in {"script", "style", "svg", "button", "input", "textarea", "select", "option", "summary"}:
        return ""
    classes = node.class_set()
    if "fraction" in classes:
        num = next((c for c in node.children if c.tag != "#text" and c.has_cls("numerator")), None)
        den = next((c for c in node.children if c.tag != "#text" and c.has_cls("denominator")), None)
        if num is not None and den is not None:
            return f"({_render_plain(num)})/({_render_plain(den)})"
    return "".join(_render_plain(child) for child in node.children)


def inline_text(node: Element, *, skip: set[int] | None = None) -> str:
    return _norm(_render_inline(node, skip=skip))


def _iter_descendants(node: Element, tag: str | None = None):
    for child in node.children:
        if child.tag == "#text":
            continue
        if tag is None or child.tag == tag:
            yield child
        yield from _iter_descendants(child, tag)


def _find_first(node: Element, tag: str | None = None, cls: str | None = None) -> Element | None:
    for child in node.children:
        if child.tag == "#text":
            continue
        if (tag is None or child.tag == tag) and (cls is None or child.has_cls(cls)):
            return child
        found = _find_first(child, tag=tag, cls=cls)
        if found is not None:
            return found
    return None


def _variant(el: Element) -> str | None:
    for token in reversed(el.classes()):
        if token not in GENERIC_CLASSES:
            return token
    return None


def _has_block_children(el: Element) -> bool:
    return any(child.tag != "#text" and child.tag in BLOCK_TAGS for child in el.children)


def _locator(el: Element, path: str) -> dict[str, Any]:
    return {
        "path": path,
        "line": el.line,
        "column": el.column,
        "element": el.order,
    }


def _unit_locator(unit: dict[str, Any]) -> dict[str, Any]:
    locator = dict(unit["locator"])
    locator["structure_path"] = unit["structure_path"]
    locator["unit_id"] = unit["unit_id"]
    locator["anchor"] = unit.get("anchor")
    locator["target"] = unit.get("target")
    return locator


def _diag(
    code: str,
    message: str,
    *,
    severity: str = "warning",
    path: str | None = None,
    locator: dict[str, Any] | None = None,
    **extra: Any,
) -> dict[str, Any]:
    if locator is None:
        locator = {"path": path, "line": None, "column": None, "element": None}
    result: dict[str, Any] = {
        "code": code,
        "severity": severity,
        "message": message,
        "locator": locator,
    }
    result.update(extra)
    return result


def _resolve_media(
    src: str,
    *,
    tag: str,
    asset_root: Path | None,
    available_assets: set[str] | None,
) -> tuple[bool | None, str | None]:
    src = (src or "").strip()
    if tag == "svg":
        return True, None
    if tag == "canvas":
        return False, "dynamic_resource"
    if tag in {"video", "audio", "iframe", "object", "embed"}:
        return False, "unknown_embed"
    if not src:
        return False, "missing_image"
    if src.startswith("data:"):
        return True, None
    if src.startswith("//") or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", src):
        return False, "external_resource"
    clean = unquote(src.split("#", 1)[0].split("?", 1)[0])
    if available_assets is not None:
        normalized = clean.lstrip("./").replace("\\", "/")
        return (True, None) if normalized in available_assets else (False, "missing_image")
    if asset_root is None:
        return None, None
    candidate = (asset_root / clean).resolve()
    try:
        candidate.relative_to(asset_root.resolve())
    except ValueError:
        return False, "missing_image"
    return (True, None) if candidate.exists() else (False, "missing_image")


def _equation_content(el: Element) -> tuple[str, list[str]]:
    direct_elements = [c for c in el.children if c.tag != "#text"]
    if direct_elements and all(c.tag == "span" for c in direct_elements) and not any(
        c.tag == "#text" and c.text.strip() for c in el.children
    ):
        lines = [inline_text(span) for span in direct_elements]
        return "", [line for line in lines if line]
    title = ""
    skip: set[int] = set()
    first_element = next((c for c in el.children if c.tag != "#text" or c.text.strip()), None)
    if first_element is not None and first_element.tag in {"strong", "b"}:
        title = inline_text(first_element)
        skip.add(id(first_element))
    raw = _render_inline(el, skip=skip)
    lines = [_norm(line) for line in raw.split("\n")]
    lines = [line for line in lines if line]
    if not title and lines:
        strong_child = next((c for c in el.children if c.tag != "#text" and c.tag in {"strong", "b"}), None)
        if strong_child is not None:
            title = inline_text(strong_child)
            skip.add(id(strong_child))
            raw = _render_inline(el, skip=skip)
            lines = [_norm(line) for line in raw.split("\n") if _norm(line)]
    if title and lines and lines[0] == title:
        lines = lines[1:]
    return title, lines


def _table_rows(table: Element) -> list[Element]:
    rows: list[Element] = []
    for child in table.children:
        if child.tag == "tr":
            rows.append(child)
        elif child.tag in {"thead", "tbody", "tfoot"}:
            rows.extend(c for c in child.children if c.tag == "tr")
    return rows


def _table_content(table: Element, path: str) -> dict[str, Any]:
    caption_node = _find_first(table, "caption")
    caption = inline_text(caption_node) if caption_node is not None else ""
    thead = _find_first(table, "thead")
    headers: list[str] = []
    header_locator: dict[str, Any] | None = None
    header_cell_locators: list[dict[str, Any]] = []
    if thead is not None:
        first_tr = _find_first(thead, "tr")
        if first_tr is not None:
            header_cells = [c for c in first_tr.children if c.tag in {"td", "th"}]
            headers = [inline_text(c) for c in header_cells]
            header_locator = _locator(first_tr, path)
            header_cell_locators = [_locator(c, path) for c in header_cells]
    body_rows = []
    for parent in table.children:
        if parent is thead or parent.tag == "caption":
            continue
        if parent.tag == "tr":
            body_rows.append(parent)
        elif parent.tag in {"tbody", "tfoot"}:
            body_rows.extend(c for c in parent.children if c.tag == "tr")
    rows: list[list[str]] = []
    row_locators: list[dict[str, Any]] = []
    cell_locators: list[list[dict[str, Any]]] = []
    for tr in body_rows:
        cells = [c for c in tr.children if c.tag in {"td", "th"}]
        if not cells:
            continue
        rows.append([inline_text(c) for c in cells])
        row_locators.append(_locator(tr, path))
        cell_locators.append([_locator(c, path) for c in cells])
    return {
        "caption": caption,
        "headers": headers,
        "header_locator": header_locator,
        "header_cell_locators": header_cell_locators,
        "rows": rows,
        "row_locators": row_locators,
        "cell_locators": cell_locators,
    }


class _Builder:
    def __init__(
        self,
        *,
        path: str,
        sha256: str,
        asset_root: Path | None,
        available_assets: set[str] | None,
    ) -> None:
        self.path = path
        self.sha256 = sha256
        self.asset_root = asset_root
        self.available_assets = available_assets
        self.units: list[dict[str, Any]] = []
        self.diagnostics: list[dict[str, Any]] = []
        self.id_to_unit: dict[str, str] = {}
        self.element_units: dict[int, str] = {}
        self.raw_refs: list[tuple[str, str, str]] = []
        self._order = 0

    # ---- unit plumbing -------------------------------------------------
    def _new_unit(
        self,
        el: Element,
        *,
        kind: str,
        role: str,
        visibility: str,
        parent: str | None,
        target: str | None,
        text: str = "",
        content: dict[str, Any] | None = None,
        variant: str | None = None,
    ) -> dict[str, Any]:
        self._order += 1
        unit_id = el.path
        unit = {
            "unit_id": unit_id,
            "kind": kind,
            "variant": variant,
            "role": role,
            "visibility": visibility,
            "parent": parent,
            "children": [],
            "target": target,
            "anchor": el.attrs.get("id") or None,
            "order": self._order,
            "structure_path": el.path,
            "locator": _locator(el, self.path),
            "text": text,
            "content": content or {},
            "references": [],
        }
        self.units.append(unit)
        self.element_units[el.order] = unit_id
        if unit["anchor"]:
            self.id_to_unit[unit["anchor"]] = unit_id
        self._register_subtree_ids(el, unit_id, skip_self=True)
        if parent:
            parent_unit = self.unit_by_id(parent)
            if parent_unit is not None:
                parent_unit["children"].append(unit_id)
        return unit

    def unit_by_id(self, unit_id: str) -> dict[str, Any] | None:
        for unit in self.units:
            if unit["unit_id"] == unit_id:
                return unit
        return None

    def _register_subtree_ids(self, el: Element, unit_id: str, *, skip_self: bool = False) -> None:
        for child in el.children:
            if child.tag == "#text":
                continue
            if not (skip_self and child is el):
                anchor = child.attrs.get("id")
                if anchor and anchor not in self.id_to_unit:
                    self.id_to_unit[anchor] = unit_id
            self._register_subtree_ids(child, unit_id)

    def _add_ref(self, unit_id: str, relation: str, raw_targets: str) -> None:
        for target in raw_targets.split():
            if target:
                self.raw_refs.append((unit_id, relation, target))

    def _collect_refs(self, unit: dict[str, Any], el: Element, *, scan_links: bool) -> None:
        for attr, relation in (("aria-labelledby", "aria-labelledby"), ("aria-describedby", "aria-describedby")):
            value = el.attrs.get(attr)
            if value:
                self._add_ref(unit["unit_id"], relation, value)
        if scan_links:
            for node in _iter_descendants(el, "a"):
                href = node.attrs.get("href", "")
                if href.startswith("#") and len(href) > 1:
                    self._add_ref(unit["unit_id"], "anchor_link", href[1:])

    # ---- diagnostics ---------------------------------------------------
    def diag(self, code: str, message: str, *, locator: dict[str, Any] | None = None, **extra: Any) -> None:
        self.diagnostics.append(_diag(code, message, locator=locator, **extra))

    # ---- traversal -----------------------------------------------------
    def build(self, root: Element) -> None:
        content_root = self._content_root(root)
        self._check_duplicate_anchors(content_root)
        self._walk_children(content_root, parent_unit=None, target=None, visibility="student", scope=None)
        self._finalize_containers()
        self._resolve_references()
        self._check_reference_targets()
        self.diagnostics.sort(key=lambda d: (d["locator"].get("element") or 10**12, d["code"]))

    @staticmethod
    def _content_root(root: Element) -> Element:
        main = _find_first(root, "main")
        if main is not None:
            return main
        body = _find_first(root, "body")
        return body if body is not None else root

    def _check_duplicate_anchors(self, root: Element) -> None:
        first: dict[str, Element] = {}
        for el in _iter_descendants(root):
            anchor = el.attrs.get("id")
            if not anchor:
                continue
            if anchor in first:
                self.diag(
                    "duplicate_anchor",
                    f"重复锚点 id={anchor}",
                    severity="error",
                    locator=_locator(el, self.path),
                    anchor=anchor,
                    first_locator=_locator(first[anchor], self.path),
                )
            else:
                first[anchor] = el

    def _walk_children(
        self,
        el: Element,
        *,
        parent_unit: str | None,
        target: str | None,
        visibility: str,
        scope: dict[str, Any] | None,
        force_teacher: bool = False,
    ) -> None:
        for child in el.children:
            if child.tag == "#text":
                if child.text.strip() and parent_unit is None:
                    # Loose text at the document root is preserved as its own paragraph.
                    self._loose_text(child, parent_unit=parent_unit, target=target, visibility=visibility)
                continue
            self._walk(child, parent_unit=parent_unit, target=target, visibility=visibility, scope=scope, force_teacher=force_teacher)

    def _loose_text(self, node: Element, *, parent_unit: str | None, target: str | None, visibility: str) -> None:
        text = _norm(node.text)
        if not text:
            return
        unit = {
            "unit_id": f"{self.path}#text-{node.order}",
            "kind": "paragraph",
            "variant": "loose-text",
            "role": "content",
            "visibility": visibility,
            "parent": parent_unit,
            "children": [],
            "target": target,
            "anchor": None,
            "order": 0,
            "structure_path": f"{self.path}#text-{node.order}",
            "locator": _locator(node, self.path),
            "text": text,
            "content": {},
            "references": [],
        }
        self._order += 1
        unit["order"] = self._order
        self.units.append(unit)
        if parent_unit:
            parent = self.unit_by_id(parent_unit)
            if parent is not None:
                parent["children"].append(unit["unit_id"])

    def _context_visibility(
        self,
        *,
        visibility: str,
        scope: dict[str, Any] | None,
        force_teacher: bool,
    ) -> str:
        if visibility == "teacher" or force_teacher:
            return "teacher"
        if scope is not None and scope.get("solution_seen"):
            return "teacher"
        return "student"

    def _walk(
        self,
        el: Element,
        *,
        parent_unit: str | None,
        target: str | None,
        visibility: str,
        scope: dict[str, Any] | None,
        force_teacher: bool = False,
    ) -> None:
        if el.tag == "#text":
            return
        if _is_skipped(el):
            return
        classes = el.class_set()
        tag = el.tag
        effective_visibility = self._context_visibility(visibility=visibility, scope=scope, force_teacher=force_teacher)

        # --- semantic containers ---------------------------------------
        if tag == "section" or ("section" in classes and tag in {"div", "article"}):
            anchor = el.attrs.get("id") or None
            unit = self._new_unit(
                el, kind="section", role="container", visibility=effective_visibility,
                parent=parent_unit, target=anchor or target,
                content={"title": "", "eyebrow": ""},
            )
            self._collect_refs(unit, el, scan_links=False)
            self._walk_children(el, parent_unit=unit["unit_id"], target=anchor or target,
                                visibility=effective_visibility, scope=scope, force_teacher=force_teacher)
            return

        if "experiment" in classes:
            unit = self._new_unit(
                el, kind="experiment", role="container", visibility=effective_visibility,
                parent=parent_unit, target=target, variant=_variant(el),
            )
            self._collect_refs(unit, el, scan_links=False)
            self._walk_children(el, parent_unit=unit["unit_id"], target=target,
                                visibility=effective_visibility, scope=scope, force_teacher=force_teacher)
            return

        is_question = (
            (tag in {"article", "fieldset"} and bool(classes & (QUESTION_CLASSES | {"question"})))
            or (tag in {"div", "section"} and bool(classes & QUESTION_DIV_CLASSES))
        )
        is_example = (not is_question) and self._is_example_container(el)
        if is_example:
            label = (
                self._first_text_by_class(el, tuple(EXAMPLE_LABEL_CLASSES))
                or self._example_heading_label(el)
            )
            title = self._first_heading_text(el)
            number = _first_number(label)
            container_visibility = "teacher" if visibility == "teacher" else "student"
            unit = self._new_unit(
                el, kind="example", role="container", visibility=container_visibility,
                parent=parent_unit, target=target,
                content={"label": label, "number": number, "title": title, "solution_unit_ids": []},
            )
            child_scope = {"kind": "example", "solution_seen": False, "container": unit["unit_id"]}
            self._walk_container_with_solution(
                el, unit=unit, child_scope=child_scope, target=target,
                visibility=container_visibility, parent_scope=scope, force_teacher=False,
            )
            return

        if is_question:
            number_text = self._first_text_by_class(el, ("q-number",)) or self._first_text_by_class(el, ("question-number", "number-chip"))
            title = self._first_heading_text(el)
            source_label = self._first_text_by_class(el, ("question-source", "source-note", "paper-tag"))
            container_visibility = "teacher" if visibility == "teacher" else "student"
            unit = self._new_unit(
                el, kind="question", role="container", visibility=container_visibility,
                parent=parent_unit, target=target,
                content={
                    "number": _first_number(number_text),
                    "title": title,
                    "source_label": source_label,
                    "solution_unit_ids": [],
                },
            )
            child_scope = {"kind": "question", "solution_seen": False, "container": unit["unit_id"]}
            self._walk_container_with_solution(
                el, unit=unit, child_scope=child_scope, target=target,
                visibility=container_visibility, parent_scope=scope, force_teacher=False,
            )
            return

        if self._is_solution_container(el):
            if visibility == "teacher":
                # Already inside a solution boundary: keep nested step wrappers transparent.
                self._walk_children(el, parent_unit=parent_unit, target=target,
                                    visibility="teacher", scope=scope, force_teacher=True)
                return
            unit = self._new_unit(
                el, kind="solution", role="solution", visibility="teacher",
                parent=parent_unit, target=target, variant=_variant(el),
            )
            if scope is not None:
                scope["solution_seen"] = True
                scope.setdefault("solution_units", []).append(unit["unit_id"])
                container = self.unit_by_id(scope.get("container", ""))
                if container is not None:
                    container["content"].setdefault("solution_unit_ids", []).append(unit["unit_id"])
            self._collect_refs(unit, el, scan_links=False)
            self._walk_children(el, parent_unit=unit["unit_id"], target=target,
                                visibility="teacher", scope=None, force_teacher=True)
            return

        # --- lists -----------------------------------------------------
        if tag in {"ul", "ol"}:
            items = [c for c in el.children if c.tag == "li"]
            unit = self._new_unit(
                el, kind="list", role="container", visibility=effective_visibility,
                parent=parent_unit, target=target,
                content={"ordered": tag == "ol", "item_ids": [], "item_count": 0},
                variant=_variant(el),
            )
            self._collect_refs(unit, el, scan_links=False)
            index = 0
            for li in items:
                if _is_skipped(li):
                    continue
                index += 1
                item = self._new_unit(
                    li, kind="list_item", role="content", visibility=effective_visibility,
                    parent=unit["unit_id"], target=target,
                    content={"index": index},
                )
                item["text"] = self._list_item_text(li)
                unit["content"]["item_ids"].append(item["unit_id"])
                self._collect_refs(item, li, scan_links=True)
                nested = [c for c in li.children if c.tag != "#text" and (c.tag in {"ul", "ol"} or self._is_solution_container(c))]
                for child in nested:
                    self._walk(child, parent_unit=item["unit_id"], target=target,
                                visibility=effective_visibility, scope=scope, force_teacher=force_teacher)
            unit["content"]["item_count"] = index
            return

        # --- equations / figures / tables ------------------------------
        if "equation" in classes:
            title, lines = _equation_content(el)
            text = "\n".join(([title] if title else []) + lines)
            unit = self._new_unit(
                el, kind="equation", role="content", visibility=effective_visibility,
                parent=parent_unit, target=target, text=text,
                content={"title": title, "lines": lines},
                variant=_variant(el),
            )
            self._collect_refs(unit, el, scan_links=True)
            return

        if tag == "figure":
            self._figure_unit(el, parent_unit=parent_unit, target=target, visibility=effective_visibility)
            return

        if tag == "table":
            content = _table_content(el, self.path)
            text = _table_text(content)
            unit = self._new_unit(
                el, kind="table", role="content", visibility=effective_visibility,
                parent=parent_unit, target=target, text=text, content=content,
            )
            self._collect_refs(unit, el, scan_links=False)
            return

        # --- disclosure blocks ------------------------------------------
        if tag == "details":
            variant = _variant(el) or "details"
            summary_node = next((c for c in el.children if c.tag == "summary"), None)
            summary = _norm("".join(_render_inline(c) for c in summary_node.children)) if summary_node is not None else ""
            content: dict[str, Any] = {"classes": el.classes(), "summary": summary}
            if summary_node is not None:
                content["summary_locator"] = _locator(summary_node, self.path)
            unit = self._new_unit(
                el, kind="block", role="container", visibility=effective_visibility,
                parent=parent_unit, target=target, variant=variant,
                content=content,
            )
            self._collect_refs(unit, el, scan_links=False)
            if summary_node is not None and summary:
                summary_unit = self._new_unit(
                    summary_node, kind="note", role="content", visibility=effective_visibility,
                    parent=unit["unit_id"], target=target, text=summary, variant="summary",
                )
                self._collect_refs(summary_unit, summary_node, scan_links=False)
            self._walk_children(el, parent_unit=unit["unit_id"], target=target,
                                visibility=effective_visibility, scope=scope, force_teacher=force_teacher)
            return

        # --- headings and block text -----------------------------------
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            skip = {
                id(node) for node in _iter_descendants(el)
                if node.class_set() & {"q-number", "step-dot"}
            }
            text = inline_text(el, skip=skip)
            if not text:
                return
            unit = self._new_unit(
                el, kind="heading", role="content", visibility=effective_visibility,
                parent=parent_unit, target=target, text=text,
                content={"level": int(tag[1])}, variant=_variant(el),
            )
            self._collect_refs(unit, el, scan_links=True)
            return

        if "eyebrow" in classes:
            text = inline_text(el)
            if text:
                unit = self._new_unit(
                    el, kind="eyebrow", role="content", visibility=effective_visibility,
                    parent=parent_unit, target=target, text=text,
                )
                self._collect_refs(unit, el, scan_links=True)
            return

        if tag in {"p", "blockquote", "legend", "dt", "dd"}:
            variant = _variant(el)
            kind = "note" if variant in {"safety", "formula-note", "caption", "note", "callout"} else "paragraph"
            text = inline_text(el)
            if not text:
                return
            unit = self._new_unit(
                el, kind=kind, role="content", visibility=effective_visibility,
                parent=parent_unit, target=target, text=text,
                content={"tag": tag}, variant=variant,
            )
            self._collect_refs(unit, el, scan_links=True)
            return

        if tag == "label":
            text = inline_text(el)
            if not text:
                return
            variant = "quiz-option" if "quiz-option" in classes else _variant(el)
            unit = self._new_unit(
                el, kind="option" if variant == "quiz-option" else "paragraph",
                role="content", visibility=effective_visibility,
                parent=parent_unit, target=target, text=text, variant=variant,
            )
            self._collect_refs(unit, el, scan_links=True)
            return

        # --- worked steps and note-like blocks -------------------------
        if "worked-step" in classes or ("step" in classes and not _has_block_children(el)):
            text = self._step_text(el)
            if not text:
                return
            unit = self._new_unit(
                el, kind="paragraph", role="content", visibility=effective_visibility,
                parent=parent_unit, target=target, text=text,
                content={"tag": el.tag, "step": True}, variant="step",
            )
            self._collect_refs(unit, el, scan_links=True)
            return

        if "callout" in classes or "safety" in classes:
            variant = _variant(el)
            if not _has_block_children(el):
                text = inline_text(el)
                if text:
                    unit = self._new_unit(
                        el, kind="note", role="content", visibility=effective_visibility,
                        parent=parent_unit, target=target, text=text, variant=variant,
                    )
                    self._collect_refs(unit, el, scan_links=True)
                return
            unit = self._new_unit(
                el, kind="block", role="container", visibility=effective_visibility,
                parent=parent_unit, target=target, variant=variant,
                content={"classes": el.classes()},
            )
            self._collect_refs(unit, el, scan_links=False)
            self._walk_children(el, parent_unit=unit["unit_id"], target=target,
                                visibility=effective_visibility, scope=scope, force_teacher=force_teacher)
            return

        # --- embeds and media outside figure ---------------------------
        if tag in {"iframe", "video", "audio", "object", "embed", "canvas"}:
            self._resource_unit(el, parent_unit=parent_unit, target=target)
            return
        if tag in {"img", "svg", "picture"}:
            self._figure_unit(el, parent_unit=parent_unit, target=target,
                              visibility=effective_visibility, standalone=True)
            return

        # --- generic blocks -------------------------------------------
        if tag in {"div", "article", "main", "header", "fieldset", "form"}:
            if "card" in classes or "practice-pair" in classes:
                unit = self._new_unit(
                    el, kind="block", role="container", visibility=effective_visibility,
                    parent=parent_unit, target=target, variant=_variant(el),
                    content={"classes": el.classes()},
                )
                self._collect_refs(unit, el, scan_links=False)
                self._walk_children(el, parent_unit=unit["unit_id"], target=target,
                                    visibility=effective_visibility, scope=scope, force_teacher=force_teacher)
                return
            if _has_block_children(el):
                self._walk_children(el, parent_unit=parent_unit, target=target,
                                    visibility=effective_visibility, scope=scope, force_teacher=force_teacher)
                return
            text = inline_text(el)
            if text:
                variant = _variant(el)
                kind = "note" if variant in {"safety", "formula-note", "caption", "note-inline"} else "paragraph"
                unit = self._new_unit(
                    el, kind=kind, role="content", visibility=effective_visibility,
                    parent=parent_unit, target=target, text=text, variant=variant,
                    content={"tag": tag},
                )
                self._collect_refs(unit, el, scan_links=True)
            return

        if tag in {"span", "a", "strong", "em", "i", "b", "u", "code", "small", "mark", "time", "abbr", "sub", "sup"}:
            text = inline_text(el)
            if text:
                unit = self._new_unit(
                    el, kind="paragraph", role="content", visibility=effective_visibility,
                    parent=parent_unit, target=target, text=text, variant="inline",
                    content={"tag": tag},
                )
                self._collect_refs(unit, el, scan_links=True)
            return

        if tag in KNOWN_TAGS:
            if _has_block_children(el):
                self._walk_children(el, parent_unit=parent_unit, target=target,
                                    visibility=effective_visibility, scope=scope, force_teacher=force_teacher)
            else:
                text = inline_text(el)
                if text:
                    unit = self._new_unit(
                        el, kind="paragraph", role="content", visibility=effective_visibility,
                        parent=parent_unit, target=target, text=text, variant=_variant(el),
                        content={"tag": tag},
                    )
                    self._collect_refs(unit, el, scan_links=True)
            return

        # Unknown elements are reported instead of silently absorbed.
        self._resource_unit(el, parent_unit=parent_unit, target=target, unknown=True)

    @staticmethod
    def _is_example_container(el: Element) -> bool:
        classes = el.class_set()
        if classes & EXAMPLE_CLASSES:
            return True
        if el.tag not in {"article", "details"} and "card" not in classes:
            return False
        for node in _iter_descendants(el):
            if node.class_set() & EXAMPLE_LABEL_CLASSES:
                text = inline_text(node)
                if text and EXAMPLE_LABEL_PATTERN.match(text):
                    return True
            if node.tag in {"h1", "h2", "h3", "h4"}:
                text = inline_text(node)
                if text and EXAMPLE_LABEL_PATTERN.match(text):
                    return True
        return False

    @staticmethod
    def _example_heading_label(el: Element) -> str:
        for node in _iter_descendants(el):
            if node.tag in {"h1", "h2", "h3", "h4"}:
                text = inline_text(node)
                if text and EXAMPLE_LABEL_PATTERN.match(text):
                    return text
        return ""

    def _walk_container_with_solution(
        self,
        el: Element,
        *,
        unit: dict[str, Any],
        child_scope: dict[str, Any],
        target: str | None,
        visibility: str,
        parent_scope: dict[str, Any] | None,
        force_teacher: bool,
    ) -> None:
        self._collect_refs(unit, el, scan_links=False)
        for child in el.children:
            if child.tag == "#text":
                continue
            if _is_skipped(child):
                continue
            child_force = force_teacher or bool(child_scope.get("solution_seen"))
            self._walk(child, parent_unit=unit["unit_id"], target=target,
                       visibility=visibility, scope=child_scope, force_teacher=child_force)

    @staticmethod
    def _is_solution_container(el: Element) -> bool:
        classes = el.class_set()
        if classes & SOLUTION_CLASSES:
            return True
        return el.tag in {"div", "section", "article", "aside"} and "answer" in classes

    def _first_text_by_class(self, el: Element, tokens: Iterable[str]) -> str:
        wanted = set(tokens)
        for node in _iter_descendants(el):
            if node.class_set() & wanted:
                text = inline_text(node)
                if text:
                    return text
        return ""

    def _first_heading_text(self, el: Element) -> str:
        for node in _iter_descendants(el):
            if node.tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                skip = {
                    child for child in _iter_descendants(node)
                    if child.class_set() & {"q-number", "step-dot"}
                }
                return inline_text(node, skip={id(c) for c in skip})
        return ""

    def _list_item_text(self, li: Element) -> str:
        skip = {
            id(child) for child in _iter_descendants(li)
            if child.tag in {"ul", "ol", "details", "figure", "table"} or "step-dot" in child.class_set()
        }
        return inline_text(li, skip=skip)

    def _step_text(self, el: Element) -> str:
        skip = {id(child) for child in _iter_descendants(el) if "step-dot" in child.class_set() or "q-number" in child.class_set()}
        return inline_text(el, skip=skip)

    def _figure_unit(
        self,
        el: Element,
        *,
        parent_unit: str | None,
        target: str | None,
        visibility: str,
        standalone: bool = False,
    ) -> None:
        caption_node = next((n for n in _iter_descendants(el, "figcaption")), None)
        caption = inline_text(caption_node) if caption_node is not None else ""
        svgs = list(_iter_descendants(el, "svg"))
        if el.tag == "svg":
            svgs = [el]
        imgs = list(_iter_descendants(el, "img"))
        if el.tag == "img":
            imgs = [el]
        title_node = next((n for n in _iter_descendants(svgs[0], "title")), None) if svgs else None
        desc_node = next((n for n in _iter_descendants(svgs[0], "desc")), None) if svgs else None
        title = inline_text(title_node) if title_node is not None else ""
        description = inline_text(desc_node) if desc_node is not None else ""
        alt = " ".join(inline_text(img) if img.children else (img.attrs.get("alt") or "") for img in imgs).strip()
        aria_label = _norm(el.attrs.get("aria-label") or "")
        if not aria_label:
            for node in [*svgs, *imgs, *_iter_descendants(el)]:
                value = node.attrs.get("aria-label")
                if value and value.strip():
                    aria_label = _norm(value)
                    break
        if not alt and aria_label:
            alt = aria_label
        if not description and aria_label:
            description = aria_label
        media: list[dict[str, Any]] = []
        diag_items: list[tuple[str, str, Element]] = []
        media_nodes: list[tuple[Element, str]] = []
        if el.tag in {"img", "svg", "picture"}:
            media_nodes.append((el, el.tag if el.tag != "picture" else "picture"))
        for node in _iter_descendants(el):
            if node.tag == "figure":
                continue
            if node.tag in {"svg", "img", "canvas", "video", "audio", "iframe", "object", "embed"}:
                # Do not record nested SVG internals or a second time for standalone roots.
                if any(node is existing for existing, _ in media_nodes):
                    continue
                media_nodes.append((node, node.tag))
            if node.tag == "picture":
                continue
        seen_nodes: set[int] = set()
        for node, kind_tag in media_nodes:
            if id(node) in seen_nodes or any(anc.tag == "svg" and anc is not node for anc in _ancestors(node, el)):
                continue
            seen_nodes.add(id(node))
            if node.tag == "picture":
                inner_img = _find_first(node, "img")
                if inner_img is None:
                    continue
                node = inner_img
                kind_tag = "img"
            if node.tag == "svg":
                src = node.attrs.get("id") or ""
                has_script = any(n.tag == "script" for n in _iter_descendants(node))
                available: bool | None = not has_script
                reason = "dynamic_resource" if has_script else None
            else:
                src = node.attrs.get("src") or node.attrs.get("data") or ""
                available, reason = _resolve_media(
                    src, tag=node.tag, asset_root=self.asset_root, available_assets=self.available_assets,
                )
            media_kind = {
                "svg": "svg", "img": "image", "canvas": "canvas", "video": "video",
                "audio": "audio", "iframe": "iframe", "object": "object", "embed": "embed",
            }.get(node.tag, node.tag)
            media.append({
                "kind": media_kind,
                "tag": node.tag,
                "src": src or None,
                "alt": node.attrs.get("alt") or None,
                "available": available,
                "locator": _locator(node, self.path),
                "structure_path": node.path,
            })
            if available is False and reason:
                diag_items.append((reason, src, node))
        if not media:
            diag_items.append(("missing_image", "figure_without_media", el))
        available_flag = bool(media) and any(m["available"] is not False for m in media)
        if not available_flag:
            role, out_visibility = "resource", "unavailable"
        else:
            role, out_visibility = "content", visibility
        text = caption or title or description or alt
        content = {
            "caption": caption,
            "title": title,
            "description": description,
            "alt": alt,
            "aria_label": aria_label,
            "available": available_flag,
            "media": media,
            "standalone": standalone,
        }
        unit = self._new_unit(
            el, kind="figure", role=role, visibility=out_visibility,
            parent=parent_unit, target=target, text=text, content=content,
        )
        self._collect_refs(unit, el, scan_links=True)
        for code, detail, node in diag_items:
            severity = "error"
            code_name = code
            if code == "external_resource":
                code_name, severity = "external_resource", "warning"
            self.diag(
                code_name,
                _media_message(code_name, detail),
                severity=severity,
                locator=_locator(node, self.path),
                unit_id=unit["unit_id"],
                detail=detail,
            )

    def _resource_unit(
        self,
        el: Element,
        *,
        parent_unit: str | None,
        target: str | None,
        unknown: bool = False,
    ) -> None:
        code = "unknown_embed" if unknown or el.tag != "canvas" else "dynamic_resource"
        content = {
            "tag": el.tag,
            "src": el.attrs.get("src") or el.attrs.get("data") or el.attrs.get("href"),
            "available": False,
            "reason": code,
        }
        unit = self._new_unit(
            el, kind="resource", role="resource", visibility="unavailable",
            parent=parent_unit, target=target, content=content, variant=el.tag,
        )
        self.diag(
            code, _media_message(code, el.tag), severity="error",
            locator=_locator(el, self.path), unit_id=unit["unit_id"], detail=el.tag,
        )

    def _finalize_containers(self) -> None:
        by_id = {unit["unit_id"]: unit for unit in self.units}
        # Fill aggregate text bottom-up.
        for unit in reversed(self.units):
            if unit["kind"] in CONTAINER_TEXT_KINDS and not unit["text"]:
                child_units = [by_id[cid] for cid in unit["children"] if by_id.get(cid, {}).get("text")]
                if unit["kind"] in {"example", "question"}:
                    # Container text is the stem only; solutions stay teacher-visible children.
                    child_units = [child for child in child_units if child["visibility"] == "student"]
                unit["text"] = "\n".join(child["text"] for child in child_units)
            if unit["kind"] == "section":
                headings = [by_id[cid] for cid in unit["children"] if by_id.get(cid, {}).get("kind") == "heading"]
                if not unit["content"].get("title") and headings:
                    unit["content"]["title"] = headings[0]["text"]
                if not unit["content"].get("eyebrow"):
                    for cid in unit["children"]:
                        child = by_id.get(cid, {})
                        if child.get("kind") == "eyebrow":
                            unit["content"]["eyebrow"] = child["text"]
                            break

    def _resolve_references(self) -> None:
        by_id = {unit["unit_id"]: unit for unit in self.units}
        for unit_id, relation, raw_target in self.raw_refs:
            unit = by_id.get(unit_id)
            if unit is None:
                continue
            resolved = self.id_to_unit.get(raw_target)
            if resolved == unit_id:
                continue
            ref = {"relation": relation, "target": raw_target, "unit_id": resolved}
            if ref not in unit["references"]:
                unit["references"].append(ref)

    def _check_reference_targets(self) -> None:
        for unit in self.units:
            for ref in unit["references"]:
                if ref["unit_id"] is None and ref["relation"] != "anchor_link":
                    # Unresolved ARIA targets are recorded as a locatable diagnostic.
                    self.diag(
                        "broken_reference",
                        f"引用目标不存在：{ref['target']}",
                        severity="warning",
                        locator=_unit_locator(unit),
                        target=ref["target"],
                        relation=ref["relation"],
                    )


def _ancestors(node: Element, stop: Element | None = None):
    cur = node.parent
    while cur is not None and cur is not stop:
        yield cur
        cur = cur.parent


def _media_message(code: str, detail: str) -> str:
    return {
        "missing_image": f"图示资源缺失或未绑定：{detail}",
        "unknown_embed": f"未知嵌入物：{detail}",
        "dynamic_resource": f"动态资源无法静态解析：{detail}",
        "external_resource": f"外部资源需另行确认可用性：{detail}",
    }.get(code, detail)


def _first_number(label: str) -> int | None:
    match = re.search(r"(\d+)", label or "")
    return int(match.group(1)) if match else None


def _table_text(content: dict[str, Any]) -> str:
    lines: list[str] = []
    if content.get("caption"):
        lines.append(content["caption"])
    if content.get("headers"):
        lines.append(" | ".join(content["headers"]))
    for row in content.get("rows", []):
        lines.append(" | ".join(row))
    return "\n".join(line for line in lines if line)


def _parse_html(html: str) -> Element:
    dom = _Dom()
    dom.feed(html)
    dom.close()
    _index_nodes(dom.root)
    return dom.root


def extract_source_units(
    html: str,
    *,
    path: str = "<memory>",
    sha256: str | None = None,
    asset_root: Path | str | None = None,
    available_assets: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Extract ordered, located source units from static HTML."""
    digest = sha256 or hashlib.sha256(html.encode("utf-8")).hexdigest()
    root = _parse_html(html)
    builder = _Builder(
        path=path,
        sha256=digest,
        asset_root=Path(asset_root) if asset_root is not None else None,
        available_assets=set(available_assets) if available_assets is not None else None,
    )
    builder.build(root)
    structure = {
        "schema": SCHEMA,
        "status": "ok",
        "reason": None,
        "source": {
            "path": path,
            "sha256": digest,
        },
        "units": builder.units,
        "diagnostics": builder.diagnostics,
    }
    structure["stats"] = {
        "units": len(builder.units),
        "by_kind": dict(sorted(Counter(u["kind"] for u in builder.units).items())),
        "diagnostics": len(builder.diagnostics),
    }
    return structure


def _relative_path(file: Path, root: Path | None) -> str:
    resolved = file.resolve()
    if root is not None:
        try:
            return resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            pass
    return file.as_posix()


def read_source_structure(
    source: Path | str,
    *,
    root: Path | str | None = None,
    expected_sha256: str | None = None,
    asset_root: Path | str | None = None,
    available_assets: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Read a source file into units; explicitly degrade on missing/mismatched source."""
    file = Path(source)
    root_path = Path(root) if root is not None else None
    rel = _relative_path(file, root_path)
    if not file.exists():
        return {
            "schema": SCHEMA,
            "status": "degraded",
            "reason": "source_missing",
            "source": {"path": rel, "sha256": None, "expected_sha256": expected_sha256},
            "units": [],
            "diagnostics": [
                _diag(
                    "source_missing", f"原文文件缺失：{rel}", severity="error",
                    path=rel, reason="source_missing",
                )
            ],
            "stats": {"units": 0, "by_kind": {}, "diagnostics": 1},
        }
    data = file.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if expected_sha256 is not None and actual != expected_sha256:
        return {
            "schema": SCHEMA,
            "status": "degraded",
            "reason": "source_digest_mismatch",
            "source": {"path": rel, "sha256": actual, "expected_sha256": expected_sha256},
            "units": [],
            "diagnostics": [
                _diag(
                    "source_digest_mismatch",
                    "原文摘要与预期不一致，拒绝从扁平文本伪造结构",
                    severity="error",
                    path=rel,
                    reason="source_digest_mismatch",
                    actual_sha256=actual,
                    expected_sha256=expected_sha256,
                )
            ],
            "stats": {"units": 0, "by_kind": {}, "diagnostics": 1},
        }
    html = data.decode("utf-8", errors="replace")
    return extract_source_units(
        html,
        path=rel,
        sha256=actual,
        asset_root=Path(asset_root) if asset_root is not None else file.parent,
        available_assets=available_assets,
    )


# ---------------------------------------------------------------------------
# Legacy payload compatibility and alignment
# ---------------------------------------------------------------------------

def _legacy_item(
    *,
    collection: str,
    item_id: str,
    target: str | None,
    kind: Any,
    text: str,
    locator: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    item = {
        "collection": collection,
        "id": item_id,
        "target": target,
        "kind": kind,
        "text": text,
        "locator": locator,
    }
    if extra:
        item.update(extra)
    return item


def _anchor_from_kp(kp_id: str | None) -> str | None:
    if not kp_id:
        return None
    return kp_id.split("#", 1)[1] if "#" in kp_id else kp_id


def _block_text_from_struct(block: dict[str, Any]) -> str:
    kind = block.get("type") or block.get("kind")
    if kind == "list":
        return "\n".join(str(item) for item in block.get("items", []))
    if kind == "table":
        lines = [str(block.get("caption") or "")]
        if block.get("headers"):
            lines.append(" | ".join(str(c) for c in block["headers"]))
        lines.extend(" | ".join(str(c) for c in row) for row in block.get("rows", []))
        return "\n".join(line for line in lines if line)
    if kind == "equation":
        lines = [str(block.get("title") or "")]
        lines.extend(str(item) for item in block.get("items", []))
        return "\n".join(line for line in lines if line)
    return str(block.get("text") or "")


def legacy_from_lesson_struct(
    structures: dict[str, Any],
    *,
    anchors: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Normalize data/lesson_struct.json into the legacy bundle shape."""
    wanted = set(anchors) if anchors is not None else None
    blocks: list[dict[str, Any]] = []
    for anchor, items in structures.items():
        if wanted is not None and anchor not in wanted:
            continue
        for index, block in enumerate(items or [], 1):
            blocks.append(
                _legacy_item(
                    collection="blocks",
                    item_id=f"{anchor}:b{index}",
                    target=anchor,
                    kind=block.get("type") or block.get("kind"),
                    text=_block_text_from_struct(block),
                )
            )
    return {"blocks": blocks, "equations": [], "visuals": []}


def legacy_from_review_content(content: dict[str, Any]) -> dict[str, Any]:
    """Normalize a review.sqlite chapter content JSON into the legacy bundle shape."""
    blocks: list[dict[str, Any]] = []
    for block in content.get("lesson_blocks", []) or []:
        blocks.append(
            _legacy_item(
                collection="blocks",
                item_id=str(block.get("id") or ""),
                target=_anchor_from_kp(block.get("knowledge_point_id")),
                kind=block.get("kind"),
                text=str(block.get("text") or ""),
            )
        )
    equations: list[dict[str, Any]] = []
    for eq in content.get("equations", []) or []:
        text = str(eq.get("text") or "")
        if eq.get("title"):
            text = f"{eq['title']}\n{text}"
        equations.append(
            _legacy_item(
                collection="equations",
                item_id=str(eq.get("id") or ""),
                target=_anchor_from_kp(eq.get("knowledge_point_id")),
                kind="equation",
                text=text,
            )
        )
    visuals: list[dict[str, Any]] = []
    for visual in content.get("visuals", []) or []:
        visuals.append(
            _legacy_item(
                collection="visuals",
                item_id=str(visual.get("id") or ""),
                target=_anchor_from_kp(visual.get("knowledge_point_id")),
                kind=visual.get("kind") or visual.get("renderer"),
                text=str(visual.get("description") or ""),
                extra={
                    "path": visual.get("path"),
                    "ordinal": visual.get("ordinal"),
                    "owner_kind": visual.get("owner_kind"),
                },
            )
        )
    return {"blocks": blocks, "equations": equations, "visuals": visuals}


def legacy_from_db_rows(
    rows: Iterable[dict[str, Any]],
    *,
    kp_anchors: dict[Any, str] | None = None,
) -> dict[str, Any]:
    """Normalize lesson_block rows read by repos.blocks into the legacy bundle shape."""
    blocks: list[dict[str, Any]] = []
    for row in rows:
        payload: Any = row.get("payload")
        if isinstance(payload, str) and payload.strip():
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                payload = None
        target = None
        if isinstance(payload, dict):
            target = payload.get("target") or _anchor_from_kp(payload.get("knowledge_point_id"))
        if target is None and kp_anchors is not None:
            target = kp_anchors.get(row.get("kp_id") or row.get("knowledge_point_id"))
        if target is None:
            code = str(row.get("code") or "")
            parts = code.split(":")
            if len(parts) >= 2 and not parts[-2].startswith("b"):
                target = parts[-2]
        text = str(row.get("text") or "")
        if not text and isinstance(payload, dict):
            if payload.get("items"):
                text = "\n".join(str(i) for i in payload["items"])
            elif payload.get("rows"):
                lines = [str(payload.get("caption") or "")]
                if payload.get("headers"):
                    lines.append(" | ".join(str(c) for c in payload["headers"]))
                lines.extend(" | ".join(str(c) for c in r) for r in payload["rows"])
                text = "\n".join(line for line in lines if line)
            elif payload.get("title") or payload.get("lines"):
                text = "\n".join(([str(payload.get("title") or "")] if payload.get("title") else []) + [str(i) for i in payload.get("lines", [])])
        blocks.append(
            _legacy_item(
                collection="blocks",
                item_id=str(row.get("code") or row.get("id") or ""),
                target=target,
                kind=row.get("kind"),
                text=text,
                locator=payload.get("locator") if isinstance(payload, dict) and isinstance(payload.get("locator"), dict) else None,
                extra={"structure_path": payload.get("structure_path")} if isinstance(payload, dict) and payload.get("structure_path") else None,
            )
        )
    return {"blocks": blocks, "equations": [], "visuals": []}


def normalize_alignment_text(text: Any) -> str:
    """Comparison key: keep math content, drop sub/sup markers and whitespace."""
    value = str(text or "")
    value = re.sub(r"[_^]\{([^{}]*)\}", r"\1", value)
    for old, new in _DASHES.items():
        value = value.replace(old, new)
    value = value.replace("|", "")
    value = re.sub(r"\s+", "", value)
    return value.lower()


def _has_markup_marker(text: str) -> bool:
    return bool(re.search(r"[_^]\{[^{}]+\}", str(text or "")))


def _legacy_bundle(legacy: dict[str, Any]) -> dict[str, Any]:
    if "lesson_blocks" in legacy and "blocks" not in legacy:
        return legacy_from_review_content(legacy)
    return {
        "blocks": list(legacy.get("blocks", []) or []),
        "equations": list(legacy.get("equations", []) or []),
        "visuals": list(legacy.get("visuals", []) or []),
    }


def _unit_by_id(structure: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {unit["unit_id"]: unit for unit in structure.get("units", [])}


def _ancestor_kinds(unit: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> set[str]:
    kinds: set[str] = set()
    parent = unit.get("parent")
    while parent:
        ancestor = by_id.get(parent)
        if ancestor is None:
            break
        kinds.add(ancestor["kind"])
        parent = ancestor.get("parent")
    return kinds


def _all_eligible_units(structure: dict[str, Any], target: str | None = None) -> list[dict[str, Any]]:
    by_id = _unit_by_id(structure)
    result = []
    for unit in structure.get("units", []):
        if unit["kind"] == "section":
            continue
        if target is not None and unit.get("target") != target:
            continue
        ancestors = _ancestor_kinds(unit, by_id)
        if ancestors & {"example", "question", "solution"} or unit["kind"] in {"example", "question", "solution"}:
            continue
        if unit["visibility"] == "teacher":
            continue
        if unit["kind"] in {"block", "experiment"}:
            continue
        if not unit["text"]:
            continue
        result.append(unit)
    return result


def _match_block_exact(
    legacy_norm: str,
    candidates: list[dict[str, Any]],
    legacy_kind: Any,
) -> dict[str, Any] | None:
    matches = []
    for unit in candidates:
        norm = normalize_alignment_text(unit["text"])
        if norm and norm == legacy_norm:
            matches.append(unit)
    if not matches:
        return None
    # Prefer list/equation/table/paragraph containers over their children.
    def priority(unit: dict[str, Any]) -> tuple[int, int]:
        order = {"list": 0, "equation": 0, "table": 0, "figure": 0, "paragraph": 1, "note": 1,
                 "heading": 1, "eyebrow": 1, "list_item": 2, "option": 2}.get(unit["kind"], 3)
        if legacy_kind in {"list", "equation", "table"} and unit["kind"] == legacy_kind:
            order -= 2
        return order, unit["order"]

    matches.sort(key=priority)
    return matches[0]


def _match_block_span(legacy_norm: str, units: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float]:
    """Find a contiguous span of units whose normalized text equals legacy text."""
    norms = [normalize_alignment_text(unit["text"]) for unit in units]
    n = len(units)
    for start in range(n):
        if not norms[start]:
            continue
        acc = ""
        for end in range(start, n):
            acc += norms[end]
            if len(acc) > len(legacy_norm):
                break
            if acc == legacy_norm:
                return units[start : end + 1], 1.0
            if not legacy_norm.startswith(acc):
                break
    # Partial fallback: locate units in order whose text appears in the legacy block.
    matched: list[dict[str, Any]] = []
    used_chars = 0
    cursor = 0
    for unit, norm in zip(units, norms):
        if not norm or len(norm) < 4:
            continue
        position = legacy_norm.find(norm, cursor)
        if position >= 0:
            matched.append(unit)
            used_chars += len(norm)
            cursor = position + len(norm)
    coverage = min(1.0, used_chars / len(legacy_norm)) if legacy_norm else 0.0
    return matched, round(coverage, 4)


def align_legacy(
    structure: dict[str, Any],
    legacy: dict[str, Any],
    *,
    available_assets: Iterable[str] | None = None,
    target: str | None = None,
) -> dict[str, Any]:
    """Align source units with legacy imported blocks/equations/visuals."""
    if structure.get("status") != "ok":
        diagnostics = list(structure.get("diagnostics", []))
        return {
            "schema": ALIGN_SCHEMA,
            "status": "degraded",
            "reason": structure.get("reason"),
            "source": structure.get("source", {}),
            "mapping": [],
            "unit_coverage": {"teaching_units": 0, "covered": 0, "uncovered": []},
            "differences": [],
            "diagnostics": diagnostics,
        }
    bundle = _legacy_bundle(legacy)
    by_id = _unit_by_id(structure)
    all_units = structure.get("units", [])
    eligible_all = _all_eligible_units(structure, target=target)
    teaching_units = [
        u for u in all_units
        if u["kind"] != "section"
        and (target is None or u.get("target") == target)
        and u["visibility"] == "student"
        and not (_ancestor_kinds(u, by_id) & {"example", "question", "solution"})
        and u["kind"] not in {"example", "question", "solution", "block", "experiment"}
        and u["text"]
    ]
    mapping: list[dict[str, Any]] = []
    differences: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    covered_units: set[str] = set()
    covered_legacy_blocks: set[str] = set()
    asset_set = set(available_assets) if available_assets is not None else None

    for item in bundle["blocks"]:
        if target is not None and item.get("target") != target:
            continue
        item_id = str(item.get("id") or "")
        legacy_text = str(item.get("text") or "")
        legacy_norm = normalize_alignment_text(legacy_text)
        record = {
            "legacy": {
                "collection": item.get("collection", "blocks"),
                "id": item_id,
                "target": item.get("target"),
                "kind": item.get("kind"),
                "text_preview": _preview(legacy_text),
                "locator": item.get("locator"),
            },
            "match": "unmatched",
            "units": [],
            "coverage": 0.0,
        }
        if not legacy_norm:
            diagnostics.append(
                _diag(
                    "unstructured_old_block", "旧讲义块为空或无法定位",
                    locator=_legacy_locator(structure, item),
                    legacy_id=item_id, target=item.get("target"), reason="empty",
                )
            )
            mapping.append(record)
            continue
        candidates = [u for u in eligible_all if target is None or u.get("target") == item.get("target") or item.get("target") is None]
        if item.get("target") is not None:
            candidates = [u for u in candidates if u.get("target") == item.get("target")]
        exact = _match_block_exact(legacy_norm, candidates, item.get("kind"))
        if exact is not None:
            record.update(match="exact", units=[exact["unit_id"]], coverage=1.0)
            covered_units.add(exact["unit_id"])
            covered_legacy_blocks.add(item_id)
            if item.get("kind") in {"teaching", "key_points"}:
                diagnostics.append(
                    _diag(
                        "unstructured_old_block",
                        "旧导出的扁平块没有元素定位与内部边界",
                        locator=_unit_locator(exact),
                        legacy_id=item_id,
                        target=item.get("target"),
                        unit_ids=[exact["unit_id"]],
                        reason="flat_export",
                    )
                )
            if _has_markup_marker(exact["text"]) and not _has_markup_marker(legacy_text):
                difference = {
                    "code": "lost_markup",
                    "legacy_id": item_id,
                    "unit_id": exact["unit_id"],
                    "detail": _markup_detail(exact["text"]),
                }
                differences.append(difference)
                diagnostics.append(
                    _diag(
                        "legacy_lost_markup",
                        "旧导入丢失上下标或公式标记",
                        locator=_unit_locator(exact),
                        legacy_id=item_id,
                        unit_id=exact["unit_id"],
                        detail=difference["detail"],
                    )
                )
            mapping.append(record)
            continue
        # Span matching across ordered source units for the same target.
        ordered = [u for u in eligible_all if item.get("target") is None or u.get("target") == item.get("target")]
        # Remove list containers from span pool so list items can match individually.
        span_units = [u for u in ordered if u["kind"] != "list" and u["kind"] != "figure"]
        span, coverage = _match_block_span(legacy_norm, span_units)
        if span and coverage >= 0.98:
            record.update(
                match="flattened" if len(span) > 1 else "partial",
                units=[u["unit_id"] for u in span],
                coverage=coverage,
            )
            covered_units.update(u["unit_id"] for u in span)
            covered_legacy_blocks.add(item_id)
            diagnostics.append(
                _diag(
                    "unstructured_old_block",
                    f"旧讲义块无元素定位，合并了 {len(span)} 个原文单元",
                    locator=_unit_locator(span[0]),
                    legacy_id=item_id,
                    target=item.get("target"),
                    unit_ids=[u["unit_id"] for u in span],
                    reason="flattened",
                )
            )
            lost = [u for u in span if _has_markup_marker(u["text"]) and not _has_markup_marker(legacy_text)]
            if lost:
                differences.append(
                    {
                        "code": "lost_markup",
                        "legacy_id": item_id,
                        "unit_id": lost[0]["unit_id"],
                        "detail": "; ".join(_markup_detail(u["text"]) for u in lost[:3]),
                    }
                )
                diagnostics.append(
                    _diag(
                        "legacy_lost_markup",
                        "旧导入丢失上下标或公式标记",
                        locator=_unit_locator(lost[0]),
                        legacy_id=item_id,
                        unit_ids=[u["unit_id"] for u in lost],
                        detail=_markup_detail(lost[0]["text"]),
                    )
                )
        elif span and coverage > 0:
            record.update(match="partial", units=[u["unit_id"] for u in span], coverage=coverage)
            covered_units.update(u["unit_id"] for u in span)
            diagnostics.append(
                _diag(
                    "unstructured_old_block",
                    f"旧讲义块只能部分定位到原文单元（覆盖 {coverage:.0%}）",
                    locator=_unit_locator(span[0]),
                    legacy_id=item_id,
                    target=item.get("target"),
                    unit_ids=[u["unit_id"] for u in span],
                    reason="partial",
                )
            )
        else:
            diagnostics.append(
                _diag(
                    "unstructured_old_block",
                    "旧讲义块无法定位到原文单元",
                    locator=_legacy_locator(structure, item),
                    legacy_id=item_id,
                    target=item.get("target"),
                    reason="unmatched",
                )
            )
        mapping.append(record)

    # Legacy equations (structured equation rows from exports).
    equation_units = [
        u for u in all_units
        if u["kind"] == "equation"
        and (target is None or u.get("target") == target)
    ]
    for item in bundle["equations"]:
        if target is not None and item.get("target") != target:
            continue
        item_id = str(item.get("id") or "")
        legacy_text = str(item.get("text") or "")
        legacy_norm = normalize_alignment_text(legacy_text)
        record = {
            "legacy": {
                "collection": "equations",
                "id": item_id,
                "target": item.get("target"),
                "kind": "equation",
                "text_preview": _preview(legacy_text),
                "locator": item.get("locator"),
            },
            "match": "unmatched",
            "units": [],
            "coverage": 0.0,
        }
        candidates = [u for u in equation_units if item.get("target") is None or u.get("target") == item.get("target")]
        exact = _match_block_exact(legacy_norm, candidates, "equation") if legacy_norm else None
        if exact is not None:
            record.update(match="exact", units=[exact["unit_id"]], coverage=1.0)
            covered_units.add(exact["unit_id"])
            if _has_markup_marker(exact["text"]) and not _has_markup_marker(legacy_text):
                difference = {
                    "code": "lost_markup",
                    "legacy_id": item_id,
                    "unit_id": exact["unit_id"],
                    "detail": _markup_detail(exact["text"]),
                }
                differences.append(difference)
                diagnostics.append(
                    _diag(
                        "legacy_lost_markup",
                        "旧导入丢失上下标或公式标记",
                        locator=_unit_locator(exact),
                        legacy_id=item_id,
                        unit_id=exact["unit_id"],
                        detail=difference["detail"],
                    )
                )
        else:
            diagnostics.append(
                _diag(
                    "legacy_equation_unmatched",
                    "旧公式无法定位到原文公式单元",
                    locator=_legacy_locator(structure, item),
                    legacy_id=item_id,
                    target=item.get("target"),
                )
            )
        mapping.append(record)

    # Legacy visuals: match figures by target order, then check asset availability.
    figure_units = [
        u for u in all_units
        if u["kind"] == "figure"
        and u["visibility"] != "teacher"
        and (target is None or u.get("target") == target)
        and not (_ancestor_kinds(u, by_id) & {"example", "question", "solution"})
    ]
    visuals_by_target: dict[Any, list[dict[str, Any]]] = {}
    for item in bundle["visuals"]:
        if target is not None and item.get("target") != target:
            continue
        visuals_by_target.setdefault(item.get("target"), []).append(item)
    for item_target, items in visuals_by_target.items():
        figures = [u for u in figure_units if u.get("target") == item_target]
        items_sorted = sorted(items, key=lambda i: (i.get("ordinal") or 0, str(i.get("id") or "")))
        for index, item in enumerate(items_sorted):
            item_id = str(item.get("id") or "")
            unit = figures[index] if index < len(figures) else None
            record = {
                "legacy": {
                    "collection": "visuals",
                    "id": item_id,
                    "target": item_target,
                    "kind": item.get("kind"),
                    "text_preview": _preview(str(item.get("text") or item.get("path") or "")),
                    "locator": item.get("locator"),
                    "path": item.get("path"),
                },
                "match": "exact" if unit is not None else "unmatched",
                "units": [unit["unit_id"]] if unit is not None else [],
                "coverage": 1.0 if unit is not None else 0.0,
            }
            if unit is not None:
                covered_units.add(unit["unit_id"])
                if asset_set is not None and item.get("path") and str(item["path"]) not in asset_set:
                    diagnostics.append(
                        _diag(
                            "missing_image",
                            f"旧导入图示资源文件缺失：{item['path']}",
                            severity="error",
                            locator=_unit_locator(unit),
                            legacy_id=item_id,
                            unit_id=unit["unit_id"],
                            detail=str(item["path"]),
                        )
                    )
            else:
                diagnostics.append(
                    _diag(
                        "legacy_visual_unmatched",
                        "旧导入图示无法对应到原文图示单元",
                        locator=_legacy_locator(structure, item),
                        legacy_id=item_id,
                        target=item_target,
                        detail=item.get("path"),
                    )
                )
            mapping.append(record)

    def _is_covered(unit: dict[str, Any]) -> bool:
        if unit["unit_id"] in covered_units:
            return True
        parent = by_id.get(unit.get("parent") or "")
        if unit["kind"] == "list_item" and parent and parent["unit_id"] in covered_units:
            return True
        if unit["kind"] == "list":
            items = [by_id.get(cid) for cid in unit["children"]]
            return bool(items) and all(item is not None and item["unit_id"] in covered_units for item in items)
        return False

    # Surface source teaching content that the legacy import never accounted for.
    for unit in teaching_units:
        if _is_covered(unit):
            continue
        diagnostics.append(
            _diag(
                "source_unit_not_imported",
                f"原文单元未在旧导入中找到对应记录：{unit['kind']}",
                severity="warning",
                locator=_unit_locator(unit),
                unit_id=unit["unit_id"],
                kind=unit["kind"],
            )
        )

    uncovered = [u["unit_id"] for u in teaching_units if not _is_covered(u)]
    diagnostics.sort(key=lambda d: (str(d["code"]), d["locator"].get("line") or 10**9, str(d.get("legacy_id") or "")))
    return {
        "schema": ALIGN_SCHEMA,
        "status": "ok",
        "source": structure.get("source", {}),
        "mapping": mapping,
        "unit_coverage": {
            "teaching_units": len(teaching_units),
            "covered": len(teaching_units) - len(uncovered),
            "uncovered": uncovered,
        },
        "differences": differences,
        "diagnostics": diagnostics,
    }


def _preview(text: str, limit: int = 140) -> str:
    value = _norm(text)
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _markup_detail(text: str) -> str:
    markers = re.findall(r"[_^]\{[^{}]+\}", text)
    return " ".join(markers[:6])


def _legacy_locator(structure: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    source = structure.get("source", {}) or {}
    return {
        "path": source.get("path"),
        "line": None,
        "column": None,
        "element": None,
        "legacy_id": item.get("id"),
        "target": item.get("target"),
        "legacy_locator": item.get("locator"),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _load_review_content(db_path: Path, chapter_id: str) -> dict[str, Any]:
    with closing(sqlite3.connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        row = conn.execute("SELECT content FROM chapter WHERE id=?", (chapter_id,)).fetchone()
    if row is None:
        raise SystemExit(f"chapter not found in review snapshot: {chapter_id}")
    return json.loads(row[0])


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    extract = sub.add_parser("extract", help="extract source units from one HTML file")
    extract.add_argument("source", type=Path)
    extract.add_argument("--root", type=Path, default=Path.cwd())
    extract.add_argument("--expected-sha256", default=None)
    extract.add_argument("--output", type=Path, default=None)

    compare = sub.add_parser("compare", help="align source units with legacy imports")
    compare.add_argument("source", type=Path)
    compare.add_argument("--root", type=Path, default=Path.cwd())
    compare.add_argument("--target", default=None)
    compare.add_argument("--lesson-struct", type=Path, default=None)
    compare.add_argument("--anchor", action="append", default=[])
    compare.add_argument("--review-db", type=Path, default=None)
    compare.add_argument("--chapter", default=None)
    compare.add_argument("--export-assets", type=Path, default=None)
    compare.add_argument("--output", type=Path, default=None)

    args = parser.parse_args(argv)
    if args.command == "extract":
        structure = read_source_structure(
            args.source, root=args.root, expected_sha256=args.expected_sha256,
        )
        payload = structure
    else:
        structure = read_source_structure(args.source, root=args.root)
        if args.lesson_struct:
            data = json.loads(args.lesson_struct.read_text(encoding="utf-8"))
            legacy = legacy_from_lesson_struct(data, anchors=args.anchor or None)
        elif args.review_db and args.chapter:
            content = _load_review_content(args.review_db, args.chapter)
            legacy = legacy_from_review_content(content)
        else:
            raise SystemExit("compare requires --lesson-struct or --review-db/--chapter")
        assets = None
        if args.export_assets:
            base = args.export_assets
            assets = {p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()}
        payload = {
            "structure": structure,
            "alignment": align_legacy(structure, legacy, available_assets=assets, target=args.target),
        }
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
