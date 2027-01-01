"""Local New Book evidence. Only verified image bytes enter isolated previews."""
import base64
from hashlib import sha256
import math
from pathlib import Path
import re
import struct
from xml.etree import ElementTree as ET
import zlib

from app import openmaic_new_book as book
from app import openmaic_svg as svg
from app import openmaic_visual_plan as visual

MAX_IMAGE = 1024 * 1024
NS = "{http://www.w3.org/2000/svg}"
TAGS = set("svg title desc defs pattern marker g circle ellipse rect line polygon polyline path text tspan".split())
ATTRS = set(("id class role aria-label aria-labelledby viewBox x y width height cx cy r rx ry "
             "x1 x2 y1 y2 points d fill fill-opacity stroke stroke-width stroke-dasharray "
             "stroke-linecap stroke-linejoin opacity font-family font-size font-weight font-style "
             "text-anchor paint-order marker-start marker-end markerWidth markerHeight refX refY "
             "orient markerUnits patternUnits dominant-baseline").split())


def require(ok, code):
    if not ok:
        raise ValueError(code)


def read(root, path, limit):
    file = (root / path).resolve()
    require(file.is_relative_to(root.resolve()) and file.is_file(), "source_missing_or_outside")
    with file.open("rb") as handle:
        data = handle.read(limit + 1)
    require(0 < len(data) <= limit, "source_size")
    return data


def png_size(data):
    """Accept bounded, non-interlaced 8-bit PNG only. Check chunks and scanlines."""
    require(data.startswith(b"\x89PNG\r\n\x1a\n"), "invalid_png")
    pos, payload = 8, bytearray()
    while pos + 12 <= len(data):
        size, tag = struct.unpack_from(">I4s", data, pos)
        chunk = data[pos+8:pos+8+size]
        end = pos + size + 12
        require(end <= len(data) and zlib.crc32(tag + chunk) == int.from_bytes(data[end-4:end], "big"),
                "png_crc")
        if pos == 8:
            require(tag == b"IHDR" and size == 13, "png_header")
            w, h, depth, color, compression, filters, interlace = struct.unpack(">IIBBBBB", chunk)
            channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
            require(0 < w <= 4096 and 0 < h <= 4096 and channels and depth == 8
                    and not (compression or filters or interlace), "png_dimensions")
            stride = 1 + w * channels
            require(stride * h <= 16_777_216, "png_size")
        elif tag == b"IDAT":
            payload.extend(chunk)
        elif tag == b"IEND":
            decoder = zlib.decompressobj()
            rows = decoder.decompress(payload, stride*h + 1)
            require(not size and end == len(data) and decoder.eof and not decoder.unused_data
                    and len(rows) == stride*h and max(rows[::stride]) <= 4, "png_data")
            return w, h
        else:
            require(tag[:1].islower() and tag != b"acTL", "unsupported_png")
        pos = end
    raise ValueError("png_truncated")


def svg_data(data):
    xml = data.decode("utf-8")
    require("<!" not in xml and "<?" not in xml, "svg_declaration")
    tree = ET.fromstring(xml)
    require(tree.tag in ("svg", NS+"svg"), "svg_root")
    ids, refs = set(), set()
    for node in tree.iter():
        require(node is tree or node.tag.removeprefix(NS) != "svg", "nested_viewport")
        require(node.tag.removeprefix(NS) in TAGS and node.attrib.keys() <= ATTRS, "unsafe_svg")
        for name, value in node.items():
            require("\\" not in value and "/*" not in value, "unsafe_css")
            if "url" in value.lower():
                match = re.fullmatch(r"url\(#([\w.-]+)\)", value)
                require(match and name in {"fill", "stroke", "marker-start", "marker-end"}, "external_svg")
                refs.add(match[1])
        if "id" in node.attrib:
            require(node.get("id") not in ids, "duplicate_id")
            ids.add(node.get("id"))
    require(refs <= ids, "missing_reference")
    view = list(map(float, tree.get("viewBox", "").replace(",", " ").split()))
    require(len(view) == 4 and all(math.isfinite(n) for n in view)
            and 0 < view[2] <= 8192 and 0 < view[3] <= 8192, "svg_dimensions")
    label = tree.get("aria-label") or next((n.text for n in tree if n.tag.removeprefix(NS) == "title"), "")
    # Standalone SVG image documents require an explicit namespace.
    if tree.tag == "svg":
        tree.set("xmlns", NS[1:-1])
    return view, label, tree, ET.tostring(tree, encoding="utf-8")


def annotation(view, tree):
    left, top, w, h = view
    scale = min(960/w, 560/h)
    box = [(1000-w*scale)/2, (600-h*scale)/2, w*scale, h*scale]
    frame = dict(type="rect", x=box[0], y=box[1], width=box[2], height=box[3])
    for index, node in enumerate(tree if tree is not None else []):
        kind = node.tag.removeprefix(NS)
        if kind not in ("circle", "rect", "line"):
            continue
        keys = visual.FIELDS[kind].split()
        raw = {k: float(node.get(k, "0")) for k in keys}
        offsets = {"x": box[0]-left*scale, "y": box[1]-top*scale}
        mapped = {k: v*scale + offsets.get(k.strip("c12"), 0) for k, v in raw.items()}
        obj = dict(id="region", role="given", type=kind, **mapped)
        visual._object(obj)
        if kind == "circle":
            x, y, r = raw["cx"], raw["cy"], raw["r"]
            bounds = x-r, y-r, x+r, y+r
        elif kind == "rect":
            x, y = raw["x"], raw["y"]
            bounds = x, y, x+raw["width"], y+raw["height"]
        else:
            bounds = raw["x1"], raw["y1"], raw["x2"], raw["y2"]
        require(all(a <= n <= b for n, a, b in zip(bounds, [left, top]*2, [left+w, top+h]*2)),
                "geometry_bounds")
        error = max(abs((mapped[k]-offsets.get(k.strip("c12"), 0))/scale-v) for k, v in raw.items())
        require(error <= 0.01, "reconstruction_error")
        return box, obj, dict(child=index, original=raw, max_error=error, tolerance=0.01,
                              semantic_review="pending", metric="source_coordinate_roundtrip")
    return box, dict(id="region", role="given", **frame), None


def extract(page, anchor, index=0, *, root=book.ROOT):
    require(page in book.MANIFEST, "unknown_page")
    source = read(root, page, 16*MAX_IMAGE)
    dom = book._SourceDOM(source.decode("utf-8"))
    walk = book.units._iter_descendants
    matches = [n for n in walk(dom.root) if n.get("id") == anchor]
    require(len(matches) == 1 and anchor, "anchor_missing_or_duplicate")
    section = matches[0]
    content = []
    for node in walk(section):
        parent = node
        while parent is not section and book._kind(parent, {}) not in ("practice", "solution"):
            parent = parent.parent
        if parent is section:
            content.append(node)
    quote = next((book.units.inline_text(n) for n in content if n.tag == "p"), "")
    title = next((book.units.inline_text(n) for n in content if n.tag in ("h1","h2","h3")), "")
    fingerprint = dict(page=page, sha256=sha256(source).hexdigest(), anchor=anchor, index=index,
                       version="new-book-visual/1", line=section.line)
    evidence = dict(sourceFingerprint=fingerprint, review_status="pending", publishable=False,
                    title=title[:256], quote=quote[:500], rights="New Book / original rights retained")
    images = [n for n in content if n.tag in ("svg", "img", "canvas", "picture", "image")]
    if not images and index == 0:
        return dict(evidence, status="no_image"), None
    require(0 <= index < len(images), "image_missing")
    node = images[index]
    fingerprint.update(selector=node.path, image_line=node.line)
    label = node.get("alt")
    if node.tag == "svg":
        data = dom.html[dom.node_offset(node):dom.ends[node]].encode()
        require(len(data) <= MAX_IMAGE, "image_size")
        mime = "image/svg+xml"
    else:
        require(node.tag == "img" and not node.get("srcset"), "unsupported_image")
        src = node.get("src") or ""
        if src.startswith("data:image/png;base64,"):
            require(len(src) <= MAX_IMAGE*4//3+28, "image_size")
            data = base64.b64decode(src.split(",", 1)[1], validate=True)
            fingerprint["resource"] = "embedded"
        else:
            require(src and not Path(src).is_absolute() and ":" not in src, "external_image")
            fingerprint["resource"] = src
            data = read(root, Path(page).parent / src, MAX_IMAGE)
        mime = "image/png" if data.startswith(b"\x89PNG") else "image/svg+xml"
    fingerprint.update(asset_sha256=sha256(data).hexdigest(), mime=mime)
    if mime == "image/png":
        view, tree = [0, 0, *png_size(data)], None
    else:
        view, description, tree, data = svg_data(data)
        label = description or label
    require(label and label.strip() and len(label) <= 500, "missing_label")
    box, obj, reconstruction = annotation(view, tree)
    fingerprint.update(crop=view, aspect=view[2]/view[3])
    return dict(evidence, status="original", label=label, box=box, annotation=obj,
                strategy="png_overlay" if tree is None else "svg_reuse",
                reconstructionEvidence=reconstruction), data


def context_for(course, target, evidence):
    """Missing narration allows only a reviewer prompt, never textbook read-aloud."""
    if course.get("teacher_script", {}).get(target, {}).get("status") == "generated":
        context = visual.build_context(course, target)
    else:
        quote = evidence["quote"] or evidence["title"]
        require(quote, "source_quote_missing")
        context = dict(language="zh", kp=dict(target=target, title=evidence["title"]),
                       needs_teacher_script=True, audience="teacher_review_only",
                       anchors=["#"+target], source_sha=course["source"]["sha256"],
                       source_quotes=[dict(selector="#"+target, text=quote)],
                       teacher_script=[dict(scene="intro", text="教师预览，请核对教材依据并补充讲解。")])
    context["visual_source"] = dict(status=evidence["status"], review_status="pending",
                                    asset=evidence["sourceFingerprint"].get("asset_sha256"),
                                    region=evidence.get("annotation"))
    return context


def preview(course, target, index=0, *, locked=None, root=book.ROOT):
    page = course["source"]["path"]
    try:
        evidence, data = extract(page, target, index, root=root)
        fp = evidence["sourceFingerprint"]
        require(fp["sha256"] == course["source"]["sha256"], "page_changed")
        if locked is not None:
            require(locked["sourceFingerprint"] == fp, "fingerprint_changed")
            require(locked == evidence, "geometry_or_label_changed")
        context = context_for(course, target, evidence)
        if data is None:
            return dict(status="no_image", fallback="retain_original", evidence=evidence, context=context)
        intro = next(p for p in course["plans"] if p["role"] == "intro" and p["kp_id"] == target)
        actions = [dict(type=verb, target="region") for verb in ("show", "highlight")]
        steps = [dict(speech_index=i, phase="explain", actions=actions if i == 0 else [])
                 for i in range(len(context["teacher_script"]))]
        # A geometric match alone cannot establish a pedagogical target.
        # Frame the full original until a reviewer selects a specific primitive.
        x, y, w, h = evidence["box"]
        frame = dict(id="region", role="given", type="rect", x=x, y=y, width=w, height=h)
        spec = dict(schema=visual.SCHEMA, kp_id=target, mode="highlight", reason="Original source region",
                    source_refs=[context["source_quotes"][0]["selector"]],
                    objects=[frame], steps=steps)
        plan = svg.build_plan(intro, spec, context)
        url = "data:" + fp["mime"] + ";base64," + base64.b64encode(data).decode("ascii")
        image = (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="white"/>'
                 f'<image x="{x}" y="{y}" width="{w}" height="{h}" href="{url}"/>')
        content = plan["scene"]["content"]
        marker = '<g id="objects">'
        require(content["html"].count(marker) == 1 and "default-src 'none';" in content["html"],
                "template_contract")
        content["html"] = content["html"].replace(marker, image + marker).replace(
            "default-src 'none';", "default-src 'none'; img-src data:;", 1)
        plan["board"].update(sourceFingerprint=fp, review_status="pending", publishable=False,
                             audience="teacher_review_only",
                             needs_teacher_script=context.get("needs_teacher_script", False),
                             document_sha256=book._sha(content["html"]))
        return dict(status="preview", plan=plan, evidence=evidence, context=context, spec=spec)
    except (ValueError, OSError, ET.ParseError, zlib.error, KeyError, StopIteration,
            TypeError, RecursionError, OverflowError) as exc:
        return dict(status="fallback", fallback="retain_original", page=page, anchor=target,
                    review_status="blocked", errors=[str(exc) if type(exc) is ValueError else type(exc).__name__])
