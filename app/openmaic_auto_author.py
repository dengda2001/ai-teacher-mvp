"""Generate isolated, source-bound narration and visual candidates for teacher review."""
from hashlib import sha256
import json
from pathlib import Path
import re
import zlib
from xml.etree.ElementTree import ParseError

from app import openmaic_guided_spec as guided
from app import openmaic_new_book as book
from app import openmaic_visual_plan as visual
from app import openmaic_visual_source as source
from app.openmaic_visual_source import require

PROMPT = "openmaic/auto_author/system.md"
EXCLUDED = re.compile(
    r"(?:^|[-_ ])(?:answers?|solutions?|questions?|quiz|practice|exercises?|worked|examples?|"
    r"exam|metadata|meta|badge|eyebrow|controls?|navigation|feedback|hints?|marking)(?:$|[-_ ])", re.I)
BLOCKED_TAGS = set("script style template nav aside footer form details summary button output input select textarea".split())
TEXT_TAGS = set("p li figcaption blockquote h3 h4 dt dd math".split())


def _excluded(node):
    return (node.tag in BLOCKED_TAGS or "hidden" in node.attrs or node.get("aria-hidden") == "true"
            or EXCLUDED.search(" ".join(node.classes() + [node.get("id") or ""]))
            or book._kind(node, {}) in ("solution", "practice", "example"))


def evidence_context(source_path, target, *, image_index=0, root=book.ROOT):
    file = Path(source_path)
    if str(file) in book.MANIFEST:
        file = root / file
    page = file.resolve().relative_to(root.resolve()).as_posix()
    require(page in book.MANIFEST, "unknown_page")
    data = source.read(root, page, 16 * source.MAX_IMAGE)
    dom = book._SourceDOM(data.decode("utf-8"))
    walk = book.units._iter_descendants
    matches = [node for node in walk(dom.root) if node.get("id") == target]
    require(len(matches) == 1 and target, "anchor_missing_or_duplicate")
    section = matches[0]
    require(book._kind(section, {}) == "kp", "not_kp")
    parent = section
    while parent is not dom.root and parent.tag not in ("body", "html"):
        require(not _excluded(parent), "excluded_kp")
        parent = parent.parent
    title, quotes, size = "", [], 0
    allowed_images = set()
    for node in walk(section):
        parent = node
        while parent is not section and not _excluded(parent):
            parent = parent.parent
        if parent is not section:
            continue
        if node.tag in ("img", "svg"):
            allowed_images.add(node.path)
        if node.tag not in TEXT_TAGS | {"h1", "h2"} and not node.class_set() & {"formula", "equation"}:
            continue
        if any(_excluded(child) for child in walk(node)):
            continue
        text = book.units.inline_text(node).strip()
        if not text or re.match(r"^(?:answer|solution|question|exercise|example|答案|解析|例题)\b", text, re.I):
            continue
        if node.tag in {"h1", "h2", "h3"} and not title:
            title = text[:256]
        elif len(text) <= 1000 and size + len(text) <= 4800 and len(quotes) < 32:
            quotes.append(dict(selector=f"q{len(quotes)+1}", path=node.path, line=node.line, text=text))
            size += len(text)
    require(quotes and size >= 20, "insufficient_teaching_evidence")
    evidence, _ = source.extract(page, target, index=image_index, root=root)
    fp = evidence["sourceFingerprint"]
    require(fp["sha256"] == sha256(data).hexdigest(), "page_changed")
    require("selector" not in fp or fp["selector"] in allowed_images, "excluded_image")
    evidence.update(title=title, quote=quotes[0]["text"][:500])
    return dict(kp=dict(target=target, title=title), language="zh", anchors=["#"+target],
                source_page=page, source_sha=fp["sha256"], source_quotes=quotes, visual_source=evidence)


def _script_errors(spec, context):
    if not isinstance(spec, dict) or set(spec) != {"teacher_script"}:
        return ["teacher_script_required"]
    speech = spec["teacher_script"]
    if not isinstance(speech, list) or not 4 <= len(speech) <= 6:
        return ["need_4_to_6_units"]
    refs = {q["selector"] for q in context["source_quotes"]}
    seen = set()
    for unit in speech:
        if not (isinstance(unit, dict) and set(unit) in ({"text", "source_ref"}, {"scene", "text", "source_ref"})
                and unit.get("scene", "intro") == "intro"):
            return ["每段仅可含 text 和 source_ref 两个键"]
        if not isinstance(unit["source_ref"], str) or unit["source_ref"] not in refs:
            return ["source_ref 必须为单个字符串，只能选一个编号：" + ", ".join(sorted(refs))]
        text = unit["text"]
        if (not isinstance(text, str) or not 10 <= len(text) <= 120 or visual.UNSAFE.search(text)
                or len(re.findall(r"[一-鿿]", text)) < 8 or text in seen
                or re.search(r"[A-Za-z]{5,}", text)
                or any(text in q["text"] or (len(q["text"]) >= 16 and q["text"] in text)
                       for q in context["source_quotes"])):
            return ["用自然中文叙述，避免英文单词、重复和照抄"]
        seen.add(text)
    return []


def _layout_errors(spec, context):
    errors = visual.validate_candidate(spec, context)
    if errors:
        hints = {
            "arc_sweep": "arc requires 0 < end - start < 360. Use circle for a full turn.",
            "visibility_order": "Show hidden objects once only. Highlight only visible objects.",
            "early_answer": (
                "If the teacher script has no prediction question, delete answer objects and all actions "
                "targeting them; do not relabel answers as given. Keep the step-by-step drawing of "
                "explanatory objects. For a genuine prediction question, align predict with that question "
                "and use exactly one later reveal aligned with the spoken answer; show or draw answer "
                "objects only in that reveal."
            ),
            "phase_order": (
                "Use only explain, predict, or reveal phases. If the teacher script has no prediction "
                "question, use explain, delete answer objects and all actions targeting them, and keep "
                "step-by-step explanatory drawing; never relabel answers as given. For a genuine "
                "prediction question, align predict with the question and exactly one subsequent reveal "
                "with its spoken answer; show or draw answer objects only in that reveal."
            ),
            "source_refs": "Copy exact selector IDs from source_quotes, for example q1.",
            "circle_bounds": "Leave a full radius on all four sides of each circle or arc.",
        }
        return [hints.get(error, error) for error in errors]
    objects = {obj["id"]: obj for obj in spec["objects"]}
    boxes = {}
    for step in spec["steps"]:
        for action in step["actions"]:
            key = action["target"]
            obj = objects[key]
            if obj["type"] not in ("formula", "text"):
                continue
            verb = action["type"]
            if verb == "erase":
                boxes.pop(key, None)
            elif verb in ("show", "draw", "move"):
                x, y = obj["x"] + action.get("dx", 0), obj["y"] + action.get("dy", 0)
                font = 44 if obj["type"] == "formula" else 36
                width = sum(0.66 if c.isascii() else 1 for c in obj["text"]) * font
                right = x + width
                if x < 8 or right > 992 or y < font+8 or y > 580:
                    return [f"label {key} out of bounds, shorten it and leave margins"]
                boxes[key] = (x, y-font, right, y+14)
        for key, (x, y, r, b) in boxes.items():
            for other, (left, top, right, bottom) in boxes.items():
                if key < other and x < right and r > left and y < bottom and b > top:
                    return [f"labels {key}, {other} overlap, separate baselines by 80"]
    return []


def _context(base, script):
    return dict(base, teacher_script=script, layout=dict(
        text_anchor="left baseline", text_px=36, formula_px=44, margin=48,
        min_row_spacing=80, max_label_characters=8, avoid_overlap=True,
        guidance="文字和公式用左端定位，优先 x=80，每行一个，y 取 90、190、290、390、490。最多五个短标签。图形旁边预留空白。"))


def _provenance():
    return dict(parser=book.CONTRACT, parser_version=book.VERSION, model=guided.MODEL,
                script_prompt=book._sha(guided.read_prompt(PROMPT)),
                visual_prompt=book._sha(guided.read_prompt(visual.PROMPT_PATH)),
                schema=visual.SCHEMA)


def _version(context, candidate):
    return book._sha(book._json([_provenance(), context, candidate]))


def generate(source_path, target, directory, *, image_index=0, post=None, root=book.ROOT):
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    report = dict(status="fallback", fallback="retain_original", review_status="blocked",
                  budget_limit_cny=guided.LIMIT)
    try:
        base = evidence_context(source_path, target, image_index=image_index, root=root)
        narration = guided.generate_validated(
            base, out, prompt_path=PROMPT, source_sha=base["source_sha"],
            validator=_script_errors, label="teacher-script", post=post)
        if narration["status"] != "generated":
            report.update(stage="script", errors=narration["errors"])
        else:
            context = _context(base, [dict(unit, scene="intro") for unit in narration["spec"]["teacher_script"]])
            plan = visual.generate_context(context, out, post=post, validator=_layout_errors)
            if plan["status"] != "generated":
                report.update(stage="visual", errors=plan["errors"])
            else:
                candidate = plan["spec"]
                guided._save(out / "context.json", context)
                guided._save(out / "candidate.json", candidate)
                report = dict(status="generated", provenance=_provenance(), version=_version(context, candidate),
                              review_status="pending", semantic_review="pending", publishable=False,
                              layout_check="estimated_label_bounds_and_overlap", model=guided.MODEL,
                              budget_limit_cny=guided.LIMIT, mode=candidate["mode"],
                              usage=[narration["usage"], plan["usage"]],
                              cached=bool(narration.get("cached") and plan.get("cached")))
        report["peak_cny"] = sum(json.loads(p.read_text())["peak_cny"] for p in (out/"attempts").glob("*.json"))
    except (ValueError, OSError, TypeError, KeyError, ParseError, zlib.error, RecursionError, OverflowError) as exc:
        code = str(exc) if type(exc) is ValueError and re.fullmatch(r"\w+", str(exc)) else type(exc).__name__
        report.update(status="fallback", fallback="retain_original", review_status="blocked", errors=[code])
    guided._save(out / "report.json", report)
    return report


def load_verified(directory, source_path, *, root=book.ROOT):
    out = Path(directory)
    report = json.loads((out/"report.json").read_text())
    require(report["status"] == "generated" and report["review_status"] == "pending"
            and report["publishable"] is False and report["semantic_review"] == "pending", "blocked")
    context = json.loads((out/"context.json").read_text())
    candidate = json.loads((out/"candidate.json").read_text())
    index = context["visual_source"]["sourceFingerprint"]["index"]
    base = evidence_context(source_path, context["kp"]["target"], image_index=index, root=root)
    script = context["teacher_script"]
    require(context == _context(base, script), "source_mismatch")
    require(not _script_errors(dict(teacher_script=script), base)
            and all(unit.get("scene") == "intro" for unit in script), "script_invalid")
    require(not _layout_errors(candidate, context), "visual_invalid")
    require(report.get("provenance") == _provenance() and _version(context, candidate) == report["version"],
            "version_changed")
    return context, candidate, report
