"""MAIC-15C-2A: generic whiteboard-guided teaching scene compiler.

A board lesson is declarative data (`openmaic-board/1`, teacher-editable JSON):
teacher speech interleaved with native OpenMAIC actions (whiteboard
wb_open/wb_clear/wb_draw_text/wb_draw_latex/wb_draw_line, spotlight/laser) and
whiteboard content. This module validates any spec and compiles it into a
native slide plan; no per-course Python branches. The physics heat spec lives
in content/openmaic_boards/physics_heat.heat.json.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from app import openmaic_scenes as native

SCHEMA = "openmaic-board/1"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SPEC = ROOT / "content/openmaic_boards/physics_heat.heat.json"
SLIDE_REFS = ("title", "body")
PURE_WB = ("wb_open", "wb_close", "wb_clear")


def load_spec(path: str | Path) -> dict[str, Any]:
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    validate_spec(spec)
    return spec


def validate_spec(spec: Any) -> None:
    if not isinstance(spec, dict) or spec.get("schema") != SCHEMA:
        raise ValueError("invalid_board_schema")
    allowed = {"schema", "kp_id", "after_role", "title", "body", "actions", "source_refs", "question"}
    if set(spec) - allowed:
        raise ValueError("invalid_board_fields")
    for key in ("kp_id", "title", "body"):
        if not isinstance(spec.get(key), str) or not spec[key].strip():
            raise ValueError("invalid_board_fields")
    if not isinstance(spec.get("after_role", "intro"), str):
        raise ValueError("invalid_board_fields")
    actions = spec.get("actions")
    if not isinstance(actions, list) or not actions:
        raise ValueError("invalid_board_actions")
    render_actions(spec, {ref: ref for ref in SLIDE_REFS})


def slide_canvas(seed: str, title: str, body: str) -> tuple[dict[str, Any], dict[str, str]]:
    content, ids = native._slide_canvas(
        seed, title, body, [dict(rule="", observable="")], dict(prompt=""), "",
    )
    content["canvas"]["elements"] = content["canvas"]["elements"][:2]
    return content, ids


def render_actions(spec: dict[str, Any], ids: dict[str, str]) -> list[dict[str, Any]]:
    """Resolve slide element refs and return native OpenMAIC actions (no ids)."""
    actions: list[dict[str, Any]] = []
    draws = 0
    for raw in spec["actions"]:
        if not isinstance(raw, dict):
            raise ValueError("invalid_board_action")
        op = copy.deepcopy(raw)
        kind = op.get("type")
        if kind == "speech":
            if set(op) != {"type", "text"} or not isinstance(op["text"], str) or not op["text"].strip():
                raise ValueError("invalid_speech")
            actions.append(op)
        elif kind in ("spotlight", "laser"):
            ref = op.pop("target", None)
            if ref not in ids or set(op) != {"type"}:
                raise ValueError("invalid_slide_target")
            actions.append({"type": kind, "elementId": ids[ref]})
        elif kind in PURE_WB:
            if set(op) != {"type"}:
                raise ValueError("invalid_whiteboard_action")
            actions.append(op)
        elif kind == "wb_draw_text":
            if not all(key in op for key in ("content", "x", "y")) or set(op) - {
                "type", "x", "y", "width", "height", "content", "fontSize", "color", "elementId",
            }:
                raise ValueError("invalid_whiteboard_action")
            draws += 1
            actions.append(op)
        elif kind == "wb_draw_latex":
            if not all(key in op for key in ("latex", "x", "y")) or set(op) - {
                "type", "x", "y", "width", "height", "latex", "color", "elementId",
            }:
                raise ValueError("invalid_whiteboard_action")
            draws += 1
            actions.append(op)
        elif kind == "wb_draw_line":
            if not all(key in op for key in ("startX", "startY", "endX", "endY")) or set(op) - {
                "type", "startX", "startY", "endX", "endY", "color", "width", "style", "points", "elementId",
            }:
                raise ValueError("invalid_whiteboard_action")
            draws += 1
            actions.append(op)
        else:
            raise ValueError("unsupported_board_action")
    if not draws:
        raise ValueError("board_requires_whiteboard_draw")
    return actions


def build_board_plan(intro_plan: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """Create a slide plan from a KP intro plan and any validated board spec."""
    validate_spec(spec)
    plan = copy.deepcopy(intro_plan)
    content, ids = slide_canvas(f"board:{spec['kp_id']}:{spec['title']}", spec["title"], spec["body"])
    plan["role"] = "board"
    plan["title"] = spec["title"]
    plan["scene"] = {
        "id": "scene_board_placeholder",
        "stageId": intro_plan["scene"]["stageId"],
        "title": spec["title"],
        "order": intro_plan["scene"].get("order", 1) + 1,
        "type": "slide",
        "content": content,
        "actions": render_actions(spec, ids),
    }
    plan["scene_type"] = "slide"
    plan["evidence"] = {
        "action": {
            "type": "slide_walkthrough",
            "targets": list(ids.values())[:2],
            "visual_actions": sum(
                1 for action in plan["scene"]["actions"] if action["type"] in ("spotlight", "laser")
            ),
        }
    }
    plan["anchors"] = copy.deepcopy(intro_plan.get("anchors") or [])
    plan["assets"] = []
    plan["board"] = {
        "schema": SCHEMA,
        "spec_title": spec["title"],
        "source_refs": copy.deepcopy(spec.get("source_refs") or []),
        "question": copy.deepcopy(spec.get("question")),
    }
    return plan


def insert_board(course: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    """Insert a board scene after the requested KP role (idempotent by role)."""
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
    plan = build_board_plan(anchor, spec)
    plans.insert(plans.index(anchor) + 1, plan)
    return plan
