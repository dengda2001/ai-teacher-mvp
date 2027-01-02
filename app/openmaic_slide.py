"""Native, deterministic slide composition. Geometry is in 1000 × 562.5 canvas units."""
import base64
import re
from hashlib import sha256
from html import escape, unescape
from math import ceil
from unicodedata import east_asian_width
from xml.etree.ElementTree import ParseError

# A layout change must invalidate draft reuse without invalidating the
# native scene contract of an already approved or published revision.
LAYOUT_VERSION = "semantic-layout/3"


def bind_figures(kp, structure, source):
    """Bind the first static illustration of each segment by exact T43 media locator."""
    if sha256(source).hexdigest() != kp["source"]["sha256"]:
        raise ValueError("slide_source_changed")
    lines = source.decode("utf-8-sig").split("\n")
    units = {unit["unit_id"]: unit for unit in structure["units"]}
    for segment in kp["segments"]:
        assets = segment.get("assets")
        if not assets or segment["sceneType"] != "slide":
            continue
        unit = units.get(assets[0].get("unit_id"), {})
        media = unit.get("content", {}).get("media", [])
        if not media or media[0]["kind"] != "svg" or not media[0]["available"] or media[0]["src"]:
            continue  # An id-bound diagram can depend on a script in the source page.
        loc = media[0]["locator"]
        start = loc["line"] - 1
        fragment = "\n".join(lines[start:])[loc["column"] - 1:]
        svg, close, _ = fragment.partition("</svg>")
        if close and svg.startswith("<svg ") and len(svg) < 100_000:
            assets[0]["inline_svg"] = svg + close


def figure(assets, *, expected="", seed=""):
    if not assets or not isinstance(assets, list) or not isinstance(assets[0], dict):
        return None
    svg = assets[0].get("inline_svg")
    if not isinstance(svg, str) or len(svg) > 100_000:
        return None
    from app.openmaic_visual_source import svg_data
    try:
        (_, _, w, h), _, tree, data = svg_data(svg.encode())
        labels = " ".join([*tree.itertext(), *(node.get("aria-label", "") for node in tree.iter())])
        if (re.search(r"answer|solution|答案|解析|解答|正确选项", labels, re.I)
                or any(re.search(r"answer|solution|teacher|feedback", node.get(key, ""), re.I)
                       for node in tree.iter() for key in ("id", "class"))
                or (expected and expected.casefold() in labels.casefold())):
            return None
    except (ValueError, ParseError, OverflowError):
        return None  # Unsupported source art stays in the original reader.
    if min(w, h) < 1:
        return None
    scale = min(380 / w, 315 / h)
    return dict(type="image", id="figure_" + sha256(seed.encode() + data).hexdigest()[:16],
                left=765-w*scale/2, top=272-h*scale/2, width=w*scale, height=h*scale,
                fixedRatio=True, rotate=0, src="data:image/svg+xml;base64," + base64.b64encode(data).decode())


def _lines(text, width, size):
    """Reserve room for CJK, word breaks, and explicit paragraph boundaries."""
    return sum(max(1, ceil(sum(1.05 if east_asian_width(c) in "WF" else .68 for c in line)
                           * size / width)) for line in text.splitlines())


def _block(element_id, box, text, detail, style, layout, reveal):
    x, y, width, height = box
    maximum, color, fill = style
    # Compact labels often use an ideographic space between a term and its
    # description. Keep the same hierarchy across both sides of a comparison.
    if width < 600 and not detail and "　　" in text:
        # Keep paired expressions intact, including in illustrated panels.
        text = re.sub("　{2,}", "\n", text)
    elif layout in ("comparison", "question") and width < 600 and not detail:
        term, separator, description = text.partition("　")
        if separator and term.strip() and description.strip():
            text, detail = term.strip(), description.strip()
    for size in range(maximum, 9, -1):
        secondary = max(12, round(size * .76))
        pixels = _lines(text, width-42, size)*size + _lines(detail, width-42, secondary)*secondary
        if pixels * 1.28 + 30 <= height:
            break
    else:
        raise ValueError("slide_text_too_dense")  # Keep the prior revision instead of clipping.
    # The hosted rich-text sanitizer preserves class but drops custom data
    # attributes. Keep the source marker for inspection before import.
    marker = ' class="maic-reveal-cue" data-maic-reveal="cue"' if reveal else ''
    body = "<br/>".join(escape(line) for line in text.splitlines())
    if detail:
        body += f'<br/><span style="font-size:{secondary}px;font-weight:400">{escape(detail)}</span>'
    padding = max(0, int((height - pixels*1.28 - 22)/2))
    content = (f'<p data-maic-layout="{layout}"{marker} style="font-size:{size}px;color:{color};'
               f'font-weight:600;line-height:1.28;margin:0;padding:{padding}px 10px 0;'
               f'word-wrap:break-word">{body}</p>')
    return dict(type="text", id=element_id, left=x, top=y, width=width, height=height,
                rotate=0, fill=fill, lineHeight=1.28, paragraphSpace=0, content=content,
                defaultColor=color, defaultFontName="Microsoft YaHei")


def compose(ids, rows, *, layout="concept", reveal=(), image=None):
    """Rows contain a short label and optional explanation, in native cue order."""
    title = (38, 20, 924, 80)
    footer = (38, 447, 924, 96)
    if len(rows) == 2 and image:
        layout = "illustrated"
        boxes = [title, (38, 112, 510, 322)]
    elif len(rows) == 2:
        boxes = [(54, 76, 892, 122), (54, 218, 892, 248)]
    elif image:
        layout = "illustrated"
        boxes = [title, (38, 112, 510, 155), (38, 279, 510, 155), footer]
    elif layout == "comparison":
        boxes = [title, (38, 112, 452, 322), (510, 112, 452, 322), footer]
    elif layout == "question":
        boxes = [title, (38, 112, 550, 322), (606, 112, 356, 322), footer]
    elif layout == "derivation":
        boxes = [title, (38, 112, 924, 140), (88, 264, 874, 170), footer]
    else:
        boxes = [title, (38, 112, 924, 182), (38, 306, 924, 128), footer]
    styles = [(44, "#143451", "#ffffff"), (38, "#163b62", "#edf4fb"),
              (36, "#065e55", "#e4f6ef"), (30, "#7f4116", "#fff2dc")]
    elements = [_block(key, box, label, detail, styles[i], layout, i in reveal)
                for i, (key, box, (label, detail)) in enumerate(zip(ids, boxes, rows, strict=True))]
    if image:
        elements.append(image)
    return elements


def reflow_intro(scene):
    """Recompose a saved two-target intro without changing its action references."""
    canvas = scene["content"]["canvas"]
    elements = canvas["elements"]
    if len(elements) != 2 or any(el["type"] != "text" for el in elements):
        return
    rows = [(unescape(re.sub(r"<[^>]+>", " ", el["content"])).strip(), "") for el in elements]
    canvas["elements"] = compose([el["id"] for el in elements], rows)
