"""Generate isolated, source-bound narration and visual candidates for teacher review."""
from copy import deepcopy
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


def _layout_errors(spec, context, conflicts=None):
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
                    if conflicts is not None:
                        conflicts.append(key)
                    return [f"label {key} out of bounds, shorten it and leave margins"]
                boxes[key] = (x, y-font, right, y+14)
        for key, (x, y, r, b) in boxes.items():
            for other, (left, top, right, bottom) in boxes.items():
                if key < other and x < right and r > left and y < bottom and b > top:
                    if conflicts is not None:
                        conflicts.extend([other, key])
                    return [f"labels {key}, {other} overlap, separate baselines by 80"]
    return []


def _bounds(obj):
    kind = obj["type"]
    if kind in ("formula", "text"):
        font = 44 if kind == "formula" else 36
        width = sum(0.66 if c.isascii() else 1 for c in obj["text"]) * font
        return obj["x"], obj["y"]-font, obj["x"]+width, obj["y"]+14
    if "cx" in obj:
        r = obj.get("r", 9)
        return obj["cx"]-r, obj["cy"]-r, obj["cx"]+r, obj["cy"]+r
    if "width" in obj:
        return obj["x"], obj["y"], obj["x"]+obj["width"], obj["y"]+obj["height"]
    points = obj.get("points") or [(obj["x1"], obj["y1"]), (obj["x2"], obj["y2"])]
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


def _nearest(obj, objects, offsets):
    # Reserve all geometry, including every absolute move destination. Moving a
    # label keeps every relative offset and must be safe at all destinations.
    obstacles = []
    for key, other in objects.items():
        if other is obj:
            continue
        l, t, r, b = _bounds(other)
        for dx, dy in offsets[key]:
            obstacles.append((l+dx-12, t+dy-12, r+dx+12, b+dy+12))
    left, top, right, bottom = _bounds(obj)
    moves = offsets[obj["id"]]
    positions = sorted(((x, y) for x in range(8, 993, 8) for y in range(56, 581, 8)),
                       key=lambda p: (p[0]-obj["x"])**2 + (p[1]-obj["y"])**2)
    for x, y in positions:
        for dx, dy in moves:
            a, b = x+dx, y+dy
            l, t, r, d = a, b+top-obj["y"], a+right-left, b+bottom-obj["y"]
            if l < 8 or r > 992 or t < 8 or b > 580 or any(
                    l < x2 and r > x1 and t < y2 and d > y1 for x1, y1, x2, y2 in obstacles):
                break
        else:
            return x, y
    return None


def _repair(spec, context):
    errors = _layout_errors(spec, context)
    if not errors or visual.validate_candidate(spec, context):
        return spec, [], errors
    result = deepcopy(spec)
    objects = {o["id"]: o for o in result["objects"]}
    offsets = {key: {(0, 0)} for key in objects}
    for step in result["steps"]:
        for action in step["actions"]:
            if action["type"] == "move":
                offsets[action["target"]].add((action["dx"], action["dy"]))
    changes = []
    while errors and len(changes) < len(objects):
        conflicts = []
        _layout_errors(result, context, conflicts)
        for key in conflicts:
            obj = objects[key]
            position = _nearest(obj, objects, offsets)
            if position:
                changes.append(dict(id=key, before=[obj["x"], obj["y"]], after=list(position)))
                obj["x"], obj["y"] = position
                break
        else:
            break
        errors = _layout_errors(result, context)
    return (spec, [], errors) if errors else (result, changes, [])


def _repair_errors(spec, context):
    # Keep the provider cache untouched so warm runs reproduce the same audit.
    return _repair(spec, context)[2]


def _context(base, script, *, legacy=False):
    layout = dict(
        text_anchor="left baseline", text_px=36, formula_px=44, margin=48,
        min_row_spacing=80, max_label_characters=8, avoid_overlap=True,
        guidance="文字和公式用左端定位，优先 x=80，每行一个，y 取 90、190、290、390、490。最多五个短标签。图形旁边预留空白。")
    if not legacy:
        layout.update(
            presentation="semantic-layout/1",
            guidance=(
                "依据讲解目的选择一种模式，最多五个短标签，保留原图依据。"
                "static 概念总览、highlight 对照：开头把已知信息在首步连续 show，一起展示。"
                "对照对象左右并列，建议从 x=80、520 开始，同类属性同高；只在切换关注对象时强调。"
                "drawing 构造：一侧留给图形，另一侧给短标签，讲到新增关系时再画辅助线。"
                "formula 推导：先展示条件，再按推理步骤展开公式。"
                "interaction 预测：先呈现可观察条件，预测前不展示结果，用已有证据解释变量变化。"
                "不要把普通文字拆成逐行出现的字幕。"))
    return dict(base, teacher_script=script, layout=layout)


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
            plan = visual.generate_context(context, out, post=post, validator=_repair_errors)
            if plan["status"] != "generated":
                report.update(stage="visual", errors=plan["errors"])
            else:
                candidate, changes, errors = _repair(plan["spec"], context)
                require(not errors, "layout_invalid")
                guided._save(out / "context.json", context)
                guided._save(out / "candidate.json", candidate)
                report = dict(status="generated", provenance=_provenance(), version=_version(context, candidate),
                              review_status="pending", semantic_review="pending", publishable=False,
                              layout_check="estimated_label_bounds_and_overlap", model=guided.MODEL,
                              budget_limit_cny=guided.LIMIT, mode=candidate["mode"],
                              usage=[narration["usage"], plan["usage"]],
                              cached=bool(narration.get("cached") and plan.get("cached")))
                if changes:
                    report["layout_adjustments"] = changes
                    report["original_version"] = _version(context, plan["spec"])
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
    # Old drafts can still be verified against their exact original layout and
    # version. New generation always uses the current context in its cache key.
    require(isinstance(context.get("layout"), dict)
            and context == _context(base, script, legacy="presentation" not in context["layout"]),
            "source_mismatch")
    require(not _script_errors(dict(teacher_script=script), base)
            and all(unit.get("scene") == "intro" for unit in script), "script_invalid")
    require(not _layout_errors(candidate, context), "visual_invalid")
    require(report.get("provenance") == _provenance() and _version(context, candidate) == report["version"],
            "version_changed")
    if "layout_adjustments" in report or "original_version" in report:
        original = deepcopy(candidate)
        objects = {o["id"]: o for o in original["objects"]}
        for change in reversed(report["layout_adjustments"]):
            obj = objects[change["id"]]
            obj["x"], obj["y"] = change["before"]
        require(report["original_version"] == _version(context, original)
                and _repair(original, context) == (candidate, report["layout_adjustments"], []),
                "layout_audit_mismatch")
    return context, candidate, report
