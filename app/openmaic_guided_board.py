"""MAIC-15C-2B: generic guided-board interactive scene compiler.

One reusable interactive component (`guided_board.template.html`) renders a
declarative `openmaic-guided-board/1` spec: lines split into parts that appear
left-to-right with a laser sweeping each revealed part, optional focus pulses,
and teacher speech interleaved via native widget_reveal / widget_highlight
actions. No per-course branches; content lives in editable JSON specs.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import html as html_lib
import json
import re
from pathlib import Path
from typing import Any

from app import openmaic_scenes as native

SCHEMA = "openmaic-guided-board/1"
TEMPLATE_VERSION = "guided-board-template/1"
ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = ROOT / "content/openmaic_boards/guided_board.template.html"
DEFAULT_SPEC = ROOT / "content/openmaic_boards/physics_heat.heat.guided.json"
LATEX_HOST = "/vendor/interactive/katex@0.16.38/dist/katex.min.js"
STYLES = {"heading", "body", "note", "question", "options", "formula"}
LINE_KEYS = {"id", "type", "style", "parts"}
SPEC_KEYS = {"schema", "kp_id", "after_role", "title", "intro", "lines", "steps", "source_refs", "question", "theme", "animation"}
STEP_KEYS = {"type", "text", "target"}
TARGET_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*)(?::([0-9]+))?$")

DEFAULT_THEME = {
    "bg": "#ffffff",
    "fg": "#153655",
    "muted": "#52667a",
    "accent": "#0f5c55",
    "formula": "#0f172a",
    "questionBg": "#f0f7ff",
    "questionBorder": "#0f766e",
    "highlight": "#f59e0b",
    "laser": "#f97316",
    "laserCore": "#dc2626",
    "fontFamily": "system-ui",
    "radius": "16px",
}
DEFAULT_ANIMATION = {
    "reveal": "wipe",
    "revealMs": 500,
    "staggerMs": 260,
    "sweepMs": 440,
    "focusMs": 2400,
    "pointer": "laser",
}
THEME_VARS = {
    "bg": "--board-bg",
    "fg": "--board-fg",
    "muted": "--board-muted",
    "accent": "--board-accent",
    "formula": "--board-formula",
    "questionBg": "--board-question-bg",
    "questionBorder": "--board-question-border",
    "highlight": "--board-highlight",
    "laser": "--board-laser",
    "laserCore": "--board-laser-core",
    "fontFamily": "--board-font",
    "radius": "--board-radius",
}
ANIMATION_RANGES = {"revealMs": (100, 3000), "staggerMs": (0, 2000), "sweepMs": (0, 2000), "focusMs": (0, 5000)}
ANIMATION_ENUMS = {"reveal": ("wipe", "fade"), "pointer": ("laser", "none")}
_UNSAFE_TOKEN = re.compile(r"[;{}<>\\\n\r]")


def load_spec(path: str | Path) -> dict[str, Any]:
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_spec(spec)
    return spec


def template_fingerprint() -> dict[str, str]:
    raw = TEMPLATE_PATH.read_bytes()
    return {"template_version": TEMPLATE_VERSION, "template_sha256": hashlib.sha256(raw).hexdigest()[:16]}


def spec_fingerprint(spec: dict[str, Any]) -> str:
    raw = json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _token_issue(value: Any) -> bool:
    return (not isinstance(value, str) or not value.strip() or len(value) > 120
            or bool(_UNSAFE_TOKEN.search(value)))


def _validate_style_tokens(spec: dict[str, Any]) -> None:
    theme = spec.get("theme")
    if theme is not None:
        if not isinstance(theme, dict) or set(theme) - set(DEFAULT_THEME):
            raise ValueError("invalid_board_theme")
        for value in theme.values():
            if _token_issue(value):
                raise ValueError("invalid_board_theme")
    animation = spec.get("animation")
    if animation is not None:
        if not isinstance(animation, dict) or set(animation) - set(DEFAULT_ANIMATION):
            raise ValueError("invalid_board_animation")
        for key, value in animation.items():
            if key in ANIMATION_ENUMS:
                if value not in ANIMATION_ENUMS[key]:
                    raise ValueError("invalid_board_animation")
            elif key in ANIMATION_RANGES:
                low, high = ANIMATION_RANGES[key]
                if type(value) is not int or not low <= value <= high:
                    raise ValueError("invalid_board_animation")
            else:
                raise ValueError("invalid_board_animation")


def config(spec: dict[str, Any]) -> dict[str, Any]:
    validate_spec(spec)
    theme = dict(DEFAULT_THEME)
    theme.update(spec.get("theme") or {})
    animation = dict(DEFAULT_ANIMATION)
    animation.update(spec.get("animation") or {})
    return {"theme": theme, "animation": animation, "template_version": TEMPLATE_VERSION}


def _line_map(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {line["id"]: line for line in spec.get("lines", []) if isinstance(line, dict) and "id" in line}


def _selector(spec: dict[str, Any], target: str) -> str:
    match = TARGET_RE.fullmatch(target) if isinstance(target, str) else None
    if not match:
        raise ValueError("invalid_board_target")
    lines = _line_map(spec)
    line = lines.get(match.group(1))
    if line is None:
        raise ValueError("invalid_board_target")
    if match.group(2) is None:
        return f"#line-{line['id']}"
    index = int(match.group(2))
    if index >= len(line["parts"]):
        raise ValueError("invalid_board_target")
    return f"#part-{line['id']}-{index}"


def validate_spec(spec: Any) -> None:
    if not isinstance(spec, dict) or spec.get("schema") != SCHEMA:
        raise ValueError("invalid_board_schema")
    if set(spec) - SPEC_KEYS:
        raise ValueError("invalid_board_fields")
    for key in ("kp_id", "title", "intro"):
        if not isinstance(spec.get(key), str) or not spec[key].strip():
            raise ValueError("invalid_board_fields")
    if not isinstance(spec.get("after_role", "intro"), str):
        raise ValueError("invalid_board_fields")
    lines = spec.get("lines")
    if not isinstance(lines, list) or not lines:
        raise ValueError("invalid_board_lines")
    seen_lines: set[str] = set()
    for line in lines:
        if not isinstance(line, dict) or set(line) - LINE_KEYS:
            raise ValueError("invalid_board_line")
        if not isinstance(line.get("id"), str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", line["id"]):
            raise ValueError("invalid_board_line")
        if line["id"] in seen_lines:
            raise ValueError("duplicate_board_line")
        seen_lines.add(line["id"])
        if line.get("type") not in ("latex", "text"):
            raise ValueError("invalid_board_line_type")
        if "style" in line and line["style"] not in STYLES:
            raise ValueError("invalid_board_style")
        parts = line.get("parts")
        if not isinstance(parts, list) or not parts or not all(isinstance(part, str) and part for part in parts):
            raise ValueError("invalid_board_parts")
    steps = spec.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("invalid_board_steps")
    for step in steps:
        if not isinstance(step, dict) or set(step) - STEP_KEYS:
            raise ValueError("invalid_board_step")
        kind = step.get("type")
        if kind == "speech":
            if set(step) != {"type", "text"} or not isinstance(step["text"], str) or not step["text"].strip():
                raise ValueError("invalid_board_speech")
            if re.search(r"[<>]", step["text"]):
                raise ValueError("invalid_board_speech")
        elif kind in ("reveal", "focus"):
            if set(step) != {"type", "target"} or not isinstance(step["target"], str):
                raise ValueError("invalid_board_step")
            _selector(spec, step["target"])
        else:
            raise ValueError("invalid_board_step")
    question = spec.get("question")
    if question is not None:
        if (not isinstance(question, dict) or set(question) - {"prompt", "options"}
                or not isinstance(question.get("prompt"), str) or not question["prompt"].strip()):
            raise ValueError("invalid_board_question")
        if "options" in question:
            options = question["options"]
            if (not isinstance(options, list) or not 1 <= len(options) <= 8
                    or not all(isinstance(option, str) and option.strip() for option in options)):
                raise ValueError("invalid_board_question")
    refs = spec.get("source_refs")
    if refs is not None and not isinstance(refs, list):
        raise ValueError("invalid_board_fields")
    _validate_style_tokens(spec)


def _source_figure(spec, svg, total):
    if svg is None:
        return ""
    ref = spec["source_refs"][0]
    if hashlib.sha256(svg).hexdigest() != ref["svg_sha256"]:
        raise ValueError("board_source_changed")
    x, y, width, height = ref["viewBox"]
    points = ref["points"]
    if width <= 0 or height <= 0 or len(points) != total:
        raise ValueError("invalid_board_points")
    markers = []
    for px, py in points:
        if not x <= px <= x + width or not y <= py <= y + height:
            raise ValueError("invalid_board_points")
        markers.append(f'<i hidden style="left:{100*(px-x)/width:.4f}%;top:{100*(py-y)/height:.4f}%"></i>')
    data = base64.b64encode(svg).decode("ascii")
    alt = html_lib.escape(spec["intro"], quote=True)
    return (f'<figure id="board-source"><img alt="{alt}" src="data:image/svg+xml;base64,{data}">'
            + "".join(markers) + "</figure>")


def render_html(spec: dict[str, Any], *, source_svg: bytes | None = None) -> str:
    validate_spec(spec)
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    rendered_lines: list[str] = []
    total = 0
    for line in spec["lines"]:
        style = line.get("style") or ("formula" if line["type"] == "latex" else "body")
        parts_html = []
        for index, content in enumerate(line["parts"]):
            escaped = html_lib.escape(content)
            if line["type"] == "latex":
                parts_html.append(
                    f'<span class="part latex-part" id="part-{line["id"]}-{index}" '
                    f'data-latex="{html_lib.escape(content, quote=True)}" aria-hidden="true">{escaped}</span>'
                )
            else:
                parts_html.append(
                    f'<span class="part text-part" id="part-{line["id"]}-{index}" '
                    f'aria-hidden="true">{escaped}</span>'
                )
            total += 1
        rendered_lines.append(
            f'<div class="line line-{style}" id="line-{line["id"]}">' + "".join(parts_html) + "</div>"
        )
    settings = config(spec)
    theme = settings["theme"]
    animation = settings["animation"]
    style_tokens = [f"{THEME_VARS[key]}:{value}" for key, value in theme.items()]
    style_tokens.append(f"--reveal-ms:{animation['revealMs']}ms")
    config_json = json.dumps(
        {"theme": theme, "animation": animation, "templateVersion": TEMPLATE_VERSION},
        ensure_ascii=False, separators=(",", ":"),
    ).replace("<", "\\u003c").replace("&", "\\u0026")
    return (template
            .replace("{{title_html}}", html_lib.escape(spec["title"]))
            .replace("{{intro_html}}", html_lib.escape(spec["intro"]))
            .replace("{{template_version}}", TEMPLATE_VERSION)
            .replace("{{theme_style}}", html_lib.escape(";".join(style_tokens), quote=True))
            .replace("{{reveal}}", animation["reveal"])
            .replace("{{config_json}}", config_json)
            .replace("{{figure_html}}", _source_figure(spec, source_svg, total))
            .replace("{{lines_html}}", "\n".join(rendered_lines))
            .replace("{{max_parts}}", str(total)))


def compile_actions(spec: dict[str, Any]) -> list[dict[str, Any]]:
    validate_spec(spec)
    actions: list[dict[str, Any]] = []
    for step in spec["steps"]:
        kind = step["type"]
        if kind == "speech":
            actions.append({"type": "speech", "text": step["text"]})
        elif kind == "reveal":
            actions.append({"type": "widget_reveal", "target": _selector(spec, step["target"])})
        else:
            actions.append({"type": "widget_highlight", "target": _selector(spec, step["target"])})
    return actions


def all_targets(spec: dict[str, Any]) -> list[str]:
    """OpenMAIC wrapper maps variables[0] to targets[0]; keep #board-progress first."""
    targets = ["#board-progress"]
    for line in spec["lines"]:
        targets.append(f"#line-{line['id']}")
        targets.extend(f"#part-{line['id']}-{i}" for i in range(len(line["parts"])))
    return targets


def build_plan(intro_plan: dict[str, Any], spec: dict[str, Any], *, source_svg: bytes | None = None) -> dict[str, Any]:
    validate_spec(spec)
    document = render_html(spec, source_svg=source_svg)
    actions = compile_actions(spec)
    total = sum(len(line["parts"]) for line in spec["lines"])
    board = {
        "schema": SCHEMA,
        "component": "guided-board",
        "source_refs": copy.deepcopy(spec.get("source_refs") or []),
        "question": copy.deepcopy(spec.get("question")),
        "parts": total,
        "spec_sha256": spec_fingerprint(spec),
        **template_fingerprint(),
    }
    return interactive_plan(intro_plan, spec["title"], document, actions, all_targets(spec), board)


def interactive_plan(intro_plan, title, document, actions, targets, board):
    """Shared OpenMAIC diagram adapter for compiled, trusted board documents."""
    total = board["parts"]
    plan = copy.deepcopy(intro_plan)
    plan["role"] = "board"
    plan["title"] = title
    plan["scene"] = {
        "id": "scene_board_placeholder",
        "stageId": intro_plan["scene"]["stageId"],
        "title": title,
        "order": intro_plan["scene"].get("order", 1) + 1,
        "type": "interactive",
        "content": {
            "type": "interactive",
            "html": document,
            "url": "",
            "widgetType": "diagram",
            "widgetConfig": {"type": "diagram"},
        },
        "actions": actions,
    }
    plan["scene_type"] = "interactive"
    plan["evidence"] = {
        "action": {
            "type": "interactive_experiment",
            "widgetType": "diagram",
            "targets": targets,
            "hiddenTargets": [],
            "variables": [{"name": "progress", "min": 0, "max": total, "step": 1, "default": 0}],
            "constraints": [
                {"id": "board_progress", "rule": f"0 <= progress <= {total}",
                 "description": "Number of revealed board parts."}
            ],
        }
    }
    plan["anchors"] = copy.deepcopy(intro_plan.get("anchors") or [])
    plan["assets"] = []
    plan["board"] = board
    checked = copy.deepcopy(plan)
    for index, action in enumerate(checked["scene"]["actions"]):
        action["id"] = f"act_{index:02d}"
    diagnostics: list[dict[str, Any]] = []
    native._validate_scene(checked, diagnostics)
    if diagnostics:
        raise ValueError("invalid_scene:" + diagnostics[0]["code"])
    return plan


def insert_board(course: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    validate_spec(spec)
    plans = course["plans"]
    target, after_role = spec["kp_id"], spec.get("after_role", "intro")
    if any(plan.get("kp_id") == target and plan.get("role") == "board" for plan in plans):
        raise ValueError("board_already_present")
    anchor = next(
        (plan for plan in plans if plan.get("kp_id") == target and plan.get("role") == after_role),
        None,
    )
    if anchor is None:
        raise ValueError("board_anchor_missing")
    plan = build_plan(anchor, spec)
    plans.insert(plans.index(anchor) + 1, plan)
    return plan
