"""Read-only media inventory. Never render fragments or evaluate textbook code."""
from __future__ import annotations

import base64
import math
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree


def local_file(root: Path, directory: Path, ref: str) -> Path | None:
    if not ref or re.match(r"^(?:[a-z][a-z0-9+.-]*:|/)", ref, re.I):
        return None
    try:
        file = (directory / unquote(re.split(r"[?#]", ref)[0])).resolve()
        if file.is_relative_to(root.resolve()) and file.is_file() and file.stat().st_size:
            return file
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def svg_problem(text: str) -> str:
    # Standalone SVG is XML. Inline HTML has different case-repair rules.
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return "含 XML 声明依赖，需人工检查"
    try:
        svg = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return "独立 SVG 无法解析"
    return _svg_problem(svg)


def _svg_problem(svg: ElementTree.Element) -> str:
    try:
        if svg.tag != "{http://www.w3.org/2000/svg}svg":
            return "缺 SVG 根元素或命名空间"
        box = [float(v) for v in re.split(r"[\s,]+", svg.get("viewBox", "").strip())]
        if len(box) != 4 or not all(map(math.isfinite, box)) or min(box[2:]) <= 0:
            return "viewBox 尺寸异常"
    except ValueError:
        return "viewBox 缺失、大小写或数值异常"
    for node in svg.iter():
        for attr in ("patternUnits", "patternTransform", "preserveAspectRatio",
                     "gradientUnits", "gradientTransform", "clipPathUnits", "markerWidth",
                     "markerHeight", "refX", "refY", "attributeName", "repeatCount"):
            if attr.lower() in node.attrib:
                return f"{attr} 大小写异常"
    return ""


# Per-image and per-chapter budgets apply to the generated page, never the source.
IMAGE_LIMIT = 512 * 1024
CHAPTER_LIMIT = 8 * 1024 * 1024
SVG_NS = "http://www.w3.org/2000/svg"
ElementTree.register_namespace("", SVG_NS)
SHAPES = {"text", "rect", "path", "circle", "ellipse", "line", "polyline", "polygon", "use"}
STATIC_TAGS = SHAPES | {
    "svg", "desc", "title", "defs", "marker", "pattern", "g", "tspan", "textPath",
    "mask", "symbol", "clipPath", "linearGradient", "radialGradient", "stop", "style",
}
INLINE_TAGS = {f"{{{SVG_NS}}}{tag.lower()}": f"{{{SVG_NS}}}{tag}" for tag in STATIC_TAGS}
INLINE_ATTRIBUTES = {name.lower(): name for name in (
    "viewBox", "preserveAspectRatio", "patternUnits", "patternContentUnits", "patternTransform",
    "gradientUnits", "gradientTransform", "spreadMethod", "clipPathUnits", "markerWidth",
    "markerHeight", "markerUnits", "refX", "refY", "maskUnits", "maskContentUnits",
    "startOffset", "textLength", "lengthAdjust", "pathLength", "viewTarget",
)}


def static_svg(raw: str, scripts: str) -> str | None:
    """Reparse original case-sensitive XML; permit static drawing primitives only."""
    if not raw or len(raw) > IMAGE_LIMIT or "<!DOCTYPE" in raw or "<!ENTITY" in raw or "<?" in raw:
        return None
    if not re.search(r"\sxmlns\s*=", raw.partition(">")[0]):
        raw = raw.replace("<svg", f'<svg xmlns="{SVG_NS}"', 1)
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError:
        return None
    # HTML's SVG name adjustments only apply to inline source, never standalone XML.
    for node in root.iter():
        node.tag = INLINE_TAGS.get(node.tag.lower(), node.tag)
        for key in list(node.attrib):
            canonical = INLINE_ATTRIBUTES.get(key.lower(), key)
            if canonical != key:
                if canonical in node.attrib:
                    return None
                node.attrib[canonical] = node.attrib.pop(key)
    if _svg_problem(root):
        return None
    ids = {n.get("id") for n in root.iter() if n.get("id")}
    painted = False
    for node in root.iter():
        tag = node.tag.removeprefix(f"{{{SVG_NS}}}")
        if tag not in STATIC_TAGS:
            return None
        painted |= tag in SHAPES
        # External page scripts frequently build an empty graph or update named layers.
        if node.get("id") and any(token in scripts for token in (
            f"'{node.get('id')}'", f'"{node.get("id")}"', f"#{node.get('id')}",
        )):
            return None
        for name, value in node.attrib.items():
            key = name.split("}")[-1].lower()
            if key.startswith("on") or key in ("data-render", "src", "base"):
                return None
            if key == "href" and (not value.startswith("#") or value[1:] not in ids):
                return None
        for value in [*node.attrib.values(), node.text if tag == "style" else ""]:
            clean = value or ""
            for match in re.finditer(r"url\(\s*['\"]?#([\w.-]+)['\"]?\s*\)", clean):
                if match[1] not in ids:
                    return None
                clean = clean.replace(match[0], "")
            if re.search(r"url\s*\(|@import|@keyframes|animation\s*[:\-]|javascript:|\\", clean, re.I):
                return None
    if not painted:
        return None
    # Reserialization drops comments and processing instructions; use image context only.
    try:
        data = ElementTree.tostring(root, encoding="utf-8")
    except RecursionError:
        return None
    if len(data) <= IMAGE_LIMIT:
        return "data:image/svg+xml;base64," + base64.b64encode(data).decode("ascii")
    return None


def raster_image(ref: str) -> str | None:
    if len(ref) > IMAGE_LIMIT * 4 // 3:
        return None
    match = re.fullmatch(r"data:image/(png|jpeg);base64,([A-Za-z0-9+/=]+)", ref)
    if not match:
        return None
    try:
        data = base64.b64decode(match[2], validate=True)
    except ValueError:
        return None
    signature = b"\x89PNG\r\n\x1a\n" if match[1] == "png" else b"\xff\xd8\xff"
    return ref if data.startswith(signature) else None


class MediaInventory(HTMLParser):
    def __init__(self, root: Path, path: Path, report, html: str = ""):
        super().__init__()
        self.root, self.path, self.report = root.absolute(), path.absolute(), report
        self.counts = dict(img=0, svg=0, canvas=0, video=0)
        self.locations = []
        self.script = False
        self.animation = False
        self.html = html
        self.offsets = [0] + [m.end() for m in re.finditer("\n", html)]
        self.images = []
        self.scripts = []
        self.in_script = False
        self.in_dialog = False
        self.svg_depth = 0
        self.placeholders = 0

    def handle_data(self, data):
        if self.in_script and self.html:
            self.scripts.append(data)

    def handle_endtag(self, tag):
        if tag == "dialog":
            self.in_dialog = False
        if tag == "script":
            self.in_script = False
        if tag == "svg" and self.svg_depth:
            self.svg_depth -= 1
            if not self.svg_depth and self.html:
                line, column = self.getpos()
                end = self.offsets[line - 1] + column
                raw = self.html[self.start:end] + "</svg>" if end > self.start else ""
                self.images.append(("svg", self.start_line, raw))

    def previews(self):
        budget = CHAPTER_LIMIT
        scripts = "\n".join(self.scripts)
        for tag, line, raw in self.images:
            uri = static_svg(raw, scripts) if tag == "svg" else raster_image(raw)
            if uri and len(uri) <= budget:
                budget -= len(uri)
                yield tag, line, uri
            else:
                yield tag, line, None

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        location = f"{self.path.relative_to(self.root)} · L{self.getpos()[0]}"
        if tag in self.counts:
            self.counts[tag] += 1
            self.locations.append(f"{tag} L{self.getpos()[0]}")
        if tag == "dialog":
            self.in_dialog = True
        if tag == "img" and self.in_dialog and not fields.get("src"):
            self.placeholders += 1
            self.report("dynamic_placeholder", f"{location} · 弹窗图片由原页脚本加载")
            return
        if tag == "svg":
            if not self.svg_depth and self.html:
                self.start_line, column = self.getpos()
                self.start = self.offsets[self.start_line - 1] + column
            self.svg_depth += 1
        if tag == "img" and self.html and not self.svg_depth:
            self.images.append(("img", self.getpos()[0], fields.get("src") or ""))
        if tag == "script":
            self.in_script = True
            self.script = True
        if tag.startswith("animate") or tag == "set" or "data-render" in fields:
            self.animation = True
        if tag in ("img", "source", "video", "image", "script", "use", "iframe", "object"):
            ref = fields.get("src") or fields.get("href") or fields.get("xlink:href") or fields.get("data")
            if ref and not ref.startswith(("data:", "#")):
                if not local_file(self.root, self.path.parent, ref):
                    self.report("missing_assets", f"{location} · {ref[:160]}")
            elif not ref and tag in ("img", "image", "source"):
                self.report("missing_assets", f"{location} · {tag} 缺资源地址")


def audit_media(root: Path, source: Path, html: str, export: Path, row: dict, previews=None) -> dict:
    export = export.resolve()
    issues = {}

    def flag(code, message):
        issues.setdefault(code, []).append(message)

    original = MediaInventory(root, source, flag, html)
    original.feed(html)
    original.close()
    if previews is not None:
        previews.extend(original.previews())
    exported = dict.fromkeys(original.counts, 0)
    seen = set()
    for asset in row.get("visuals", []):
        ref = asset.get("path") or ""
        path = local_file(export, export, ref)
        if not path:
            flag("missing_assets", ref or asset.get("id") or "导出图示缺路径")
            continue
        if path in seen:
            continue
        seen.add(path)
        kind = asset.get("kind")
        if kind in ("canvas", "svg-anim") or asset.get("renderer"):
            flag("check_animation", ref)
        suffix = path.suffix.lower()
        if suffix in (".svg", ".html", ".htm"):
            text = path.read_text(encoding="utf-8", errors="replace")
            if suffix == ".svg":
                problem = svg_problem(text)
                if problem:
                    flag("invalid_svg", f"{ref} · {problem}")
            fragment = MediaInventory(export, path, flag)
            fragment.feed(text)
            fragment.close()
            for tag, count in fragment.counts.items():
                exported[tag] += count
            if fragment.script or fragment.animation or fragment.counts["canvas"]:
                flag("check_animation", ref)
        elif kind == "video":
            exported["video"] += 1
        elif suffix in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif"):
            exported["img"] += 1
    for script in row.get("scripts", []):
        ref = script.get("path") or ""
        if not local_file(export, export, ref):
            flag("missing_assets", ref or "导出脚本缺路径")
    if original.counts["canvas"] or original.animation or (
        original.script and original.counts["svg"] and re.search(
            r"querySelector|getElementById|requestAnimationFrame|createElementNS", "\n".join(original.scripts)
        )
    ):
        flag("check_animation", "需在原教材核对动画、控件及脚本依赖，静态片段不能证明可以播放。")
    if original.counts["video"]:
        flag("check_video", "需核对视频文件、播放控件和格式。")
    for tag, count in original.counts.items():
        if tag == "img":
            count -= original.placeholders
        if count != exported[tag]:
            flag("media_count_mismatch", f"{tag} · 原文 {count} · 导出 {exported[tag]}")
    return dict(source=original.counts, exported=exported, locations=original.locations,
                issues={code: list(dict.fromkeys(values)) for code, values in issues.items()})
