"""Source-bound visual candidates. The model never supplies playback code or narration."""
from __future__ import annotations

from copy import deepcopy
import math
import re
from pathlib import Path

from app import openmaic_guided_spec as guided
from app.openmaic_new_book import _json, _sha

SCHEMA = "openmaic-visual-plan/1"
PROMPT_PATH = "openmaic/visual_plan/system.md"
FIELDS = {
    "text": "x y text", "formula": "x y text", "line": "x1 y1 x2 y2", "arrow": "x1 y1 x2 y2",
    "circle": "cx cy r", "arc": "cx cy r start end", "point": "cx cy",
    "function": "x y width height kind a",
    "rect": "x y width height", "polygon": "points", "polyline": "points",
}
UNSAFE = re.compile(r"[<>\\\x00-\x1f]|(?:javascript|data|https?):|on\w+\s*=", re.I)


def _require(condition, code):
    if not condition:
        raise ValueError(code)


def _string(value, limit=256):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def build_context(course: dict, target: str, language: str = "zh") -> dict:
    public = guided.build_context(course, target)
    anchors = [a for plan in course.get("plans", []) if plan.get("kp_id") == target
               for a in plan.get("anchors", []) if isinstance(a, str)]
    return {"anchors": list(dict.fromkeys(anchors)), "language": language, "kp": public["kp"], "teacher_script": public["teacher_script"],
            "source_quotes": public["source_quotes"], "source_sha": (course.get("source") or {}).get("sha256", "")}


def _context(context):
    _require(isinstance(context, dict) and isinstance(context.get("kp"), dict)
             and _string(context["kp"].get("target")) and context.get("language") in ("zh", "en"),
             "invalid_context")
    quotes = context.get("source_quotes")
    _require(isinstance(quotes, list) and quotes and all(
        isinstance(q, dict) and _string(q.get("selector"), 1024) and _string(q.get("text"), 8000)
        for q in quotes), "source_quotes_required")
    speech = context.get("teacher_script")
    _require(isinstance(speech, list) and 1 <= len(speech) <= 40 and all(
        isinstance(u, dict) and _string(u.get("text"), 4000) for u in speech), "teacher_script_required")


def _number(n, maximum, minimum=0):
    _require(type(n) in (int, float) and minimum <= n <= maximum and math.isfinite(n), "coordinate_range")


def _object(obj):
    _require(isinstance(obj, dict) and _string(obj.get("id"), 40)
             and re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", obj["id"]), "object_id")
    kind = obj.get("type")
    _require(_string(kind) and kind in FIELDS and obj.get("role") in ("given", "answer")
             and set(obj) == {"id", "type", "role", *FIELDS[kind].split()}, "object_fields")
    for key in FIELDS[kind].split():
        if key in ("text", "points", "kind", "a"):
            continue
        if key in ("start", "end"):
            _number(obj[key], 360, -360)
        else:
            _number(obj[key], 600 if "y" in key or key == "height" else 1000)
    if kind in ("text", "formula"):
        _require(_string(obj["text"], 80) and not UNSAFE.search(obj["text"]), "unsafe_label")
    elif kind in ("circle", "arc"):
        x, y, r = obj["cx"], obj["cy"], obj["r"]
        _require(0 < r <= min(x, 1000-x, y, 600-y), "circle_bounds")
        if kind == "arc":
            _require(0 < obj["end"] - obj["start"] < 360, "arc_sweep")
    elif kind in ("rect", "function"):
        if kind == "function":
            _require(obj["kind"] in ("linear", "quadratic", "sine"), "function_kind")
            _number(obj["a"], 1, -1)
        _require(0 < obj["width"] <= 1000-obj["x"] and 0 < obj["height"] <= 600-obj["y"], "rect_bounds")
    elif kind in ("line", "arrow"):
        _require((obj["x1"], obj["y1"]) != (obj["x2"], obj["y2"]), "zero_length")
    elif kind in ("polygon", "polyline"):
        points = obj["points"]
        _require(isinstance(points, list) and (3 if kind == "polygon" else 2) <= len(points) <= 32, "points")
        for p in points:
            _require(isinstance(p, list) and len(p) == 2, "point_pair")
            _number(p[0], 1000)
            _number(p[1], 600)
        _require(len(set(map(tuple, points))) == len(points), "duplicate_point")
        if kind == "polygon":
            area = sum(x*v - y*u for (x,y),(u,v) in zip(points, points[1:] + points[:1]))
            _require(abs(area) > 0, "zero_area")


def _validate_move(obj, dx, dy):
    # Offsets are absolute relative to the original geometry, never cumulative.
    _number(dx, 1000, -1000)
    _number(dy, 600, -600)
    shifted = dict(obj)
    for key in ("x", "x1", "x2", "cx", "y", "y1", "y2", "cy"):
        if key in obj:
            shifted[key] += dx if "x" in key else dy
    if "points" in obj:
        shifted["points"] = [[x + dx, y + dy] for x, y in obj["points"]]
    _object(shifted)


def _steps(steps, objects, mode, count):
    _require(isinstance(steps, list) and len(steps) == count, f"speech_count_expected_{count}")
    visible, used, verbs = set(), set(), set()
    predicted = False
    for i, step in enumerate(steps):
        _require(isinstance(step, dict) and set(step) == {"speech_index", "phase", "actions"}
                 and type(step["speech_index"]) is int and step["speech_index"] == i, "speech_index")
        phase = step["phase"]
        _require(phase in ("explain", "predict", "reveal") and (phase != "reveal" or predicted), "phase_order")
        _require(isinstance(step["actions"], list) and len(step["actions"]) <= 16, "actions")
        for action in step["actions"]:
            _require(isinstance(action, dict) and set(action) >= {"type", "target"}
                     and _string(action["target"]) and action["target"] in objects, "unknown_target")
            target, verb = action["target"], action["type"]
            obj = objects[target]
            _require(verb in ("show", "draw", "highlight", "erase", "interact", "fill", "move", "parameter"),
                     "action_type")
            extra = {"move": {"dx", "dy"}, "parameter": {"a"}}.get(verb, set())
            _require(set(action) == {"type", "target", *extra}, "action_fields")
            if verb == "move":
                _validate_move(obj, action["dx"], action["dy"])
            elif verb == "parameter":
                _require(obj["type"] == "function", "parameter_target")
                _number(action["a"], 1, -1)
            elif verb == "fill":
                _require(obj["type"] in ("polygon", "rect", "circle"), "fill_target")
            _require((target in visible) == (verb not in ("show", "draw")), "visibility_order")
            if verb in ("show", "draw"):
                _require(obj["role"] != "answer" or phase == "reveal", "early_answer")
                _require(verb != "draw" or obj["type"] != "text", "draw_text")
                visible.add(target)
            elif verb == "erase":
                visible.remove(target)
            elif verb == "interact":
                _require(mode == "interaction" and phase == "predict" and obj["role"] == "given", "interact_phase")
            used.add(target)
            verbs.add(verb)
        if phase != "explain":
            predicted = phase == "predict"
    _require(used == set(objects), "unused_object")
    if mode == "interaction":
        _require(not predicted and any(o["role"] == "answer" for o in objects.values()),
                 "interaction_requires_answer_reveal")
    if mode == "static":
        _require(verbs == {"show"} and not any(s["actions"] for s in steps[1:]), "static_show_only")
    elif mode == "formula":
        _require(any(o["type"] == "formula" for o in objects.values()), "formula_required")
    else:
        _require({"drawing": "draw", "interaction": "interact", "highlight": "highlight"}[mode] in verbs,
                 "missing_mode_action")


def validate_spec(spec, context):
    _context(context)
    _require(isinstance(spec, dict) and set(spec) == {
        "schema", "kp_id", "source_refs", "mode", "reason", "objects", "steps"
    } and spec["schema"] == SCHEMA and spec["kp_id"] == context["kp"]["target"], "schema_or_kp")
    refs = spec["source_refs"]
    selectors = {q["selector"] for q in context["source_quotes"]}
    _require(isinstance(refs, list) and refs and all(isinstance(r, str) and r in selectors for r in refs)
             and len(set(refs)) == len(refs), "source_refs")
    _require(_string(spec["reason"], 300) and not UNSAFE.search(spec["reason"]), "reason")
    _require(spec["mode"] in ("static", "highlight", "formula", "drawing", "interaction"), "mode")
    _require(isinstance(spec["objects"], list) and 1 <= len(spec["objects"]) <= 32, "object_count")
    objects = {}
    for obj in spec["objects"]:
        _object(obj)
        _require(obj["id"] not in objects, "duplicate_id")
        objects[obj["id"]] = obj
    _steps(spec["steps"], objects, spec["mode"], len(context["teacher_script"]))


def validate_candidate(spec, context):
    try:
        validate_spec(spec, context)
    except ValueError as exc:
        return [str(exc)]
    return []


def generate_context(context: dict, out_dir: str | Path, *, post=None, validator=validate_candidate) -> dict:
    try:
        _context(context)
        speech = [dict(unit, speech_index=i) for i, unit in enumerate(context["teacher_script"])]
        request = dict(context, teacher_script=speech, required_step_count=len(speech))
        result = guided.generate_validated(request, out_dir, prompt_path=PROMPT_PATH,
                                         source_sha=context.get("source_sha", ""), validator=validator,
                                         label="visual-plan", post=post)
    except (ValueError, OSError) as exc:
        result = {"status": "fallback", "errors": [str(exc) if type(exc) is ValueError else "generation_failed"]}
    result["review_status"] = "pending" if result["status"] == "generated" else "blocked"
    result["budget_limit_cny"] = guided.LIMIT
    if result["status"] == "fallback":
        result["fallback"] = "retain_original"
    else:
        result["peak_cny"] = guided.estimate(*result["usage"])
    return result


class VisualPlanStore(guided.GuidedBoardStore):
    """One review key per complete source/script/language context, never a live pointer."""

    def __init__(self, path, context):
        _context(context)
        self.context = deepcopy(context)
        self.key = SCHEMA + ":" + _sha(_json(context))
        super().__init__(path)

    def _validate(self, spec):
        validate_spec(spec, self.context)

    def submit(self, kp_key, spec):
        _require(kp_key == self.key, "context_mismatch")
        return super().submit(kp_key, spec)

    def approve(self, revision, reviewer):
        row = self.get(revision)
        _require(row["kp_key"] == self.key, "context_mismatch")
        self._validate(row["spec"])
        return super().approve(revision, reviewer)

    def latest_approved(self, kp_key):
        _require(kp_key == self.key, "context_mismatch")
        row = super().latest_approved(kp_key)
        if row:
            self._validate(row["spec"])
        return row
