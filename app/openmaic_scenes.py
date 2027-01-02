"""MAIC-03：把 T43 固定版本的 KP/segment 规划为 OpenMAIC 原生场景。

仅做纯规划/生成/校验：不访问网络、不调用模型、不写数据库。输入 `KPInput` 来自
T43 固定计划 + 教材原文来源 + 教学标注；输出 `SegmentPlan` 是带版本、幂等键、
来源证据与自动检查结果的可审核场景计划。原生播放与页面验收由后续任务完成。
"""
from __future__ import annotations

import copy
import hashlib
import re
from pathlib import Path
from typing import Any

from app import openmaic_slide as slide

SCHEMA = "openmaic-scenes/1"
RULES_VERSION = "openmaic-scenes-rules/1"
UPSTREAM_SNAPSHOT = "de331b9dcccf62d51475637292b091ef61f2c6c3"

EFFECT_AUTO_CLEAR_MS = 5000
WIDGET_STATE_BUFFER_MS = 300
LASER_MAX_SPEECH_CHARS = 120

WIDGET_TYPES = {
    "simulation",
    "diagram",
    "code",
    "game",
    "visualization3d",
    "procedural-skill",
}
WIDGET_ACTIONS = {
    "widget_highlight",
    "widget_setState",
    "widget_annotation",
    "widget_reveal",
}
SLIDE_VISUAL_ACTIONS = {"spotlight", "laser"}
SLIDE_ALLOWED_ACTIONS = {
    "spotlight",
    "laser",
    "play_video",
    "speech",
    "wb_open",
    "wb_draw_text",
    "wb_draw_shape",
    "wb_draw_chart",
    "wb_draw_latex",
    "wb_draw_table",
    "wb_draw_line",
    "wb_draw_code",
    "wb_edit_code",
    "wb_clear",
    "wb_delete",
    "wb_close",
    "discussion",
}

# 与 @openmaic/dsl validate.ts 的 ACTION_REQUIRED_FIELDS 对齐（de331b9）。
ACTION_REQUIRED_FIELDS: dict[str, dict[str, str]] = {
    "spotlight": {"elementId": "string"},
    "laser": {"elementId": "string"},
    "play_video": {"elementId": "string"},
    "speech": {"text": "string"},
    "wb_open": {},
    "wb_draw_text": {"content": "string", "x": "number", "y": "number"},
    "wb_draw_shape": {
        "shape": "string",
        "x": "number",
        "y": "number",
        "width": "number",
        "height": "number",
    },
    "wb_draw_chart": {
        "chartType": "string",
        "x": "number",
        "y": "number",
        "width": "number",
        "height": "number",
        "data": "object",
    },
    "wb_draw_latex": {"latex": "string", "x": "number", "y": "number"},
    "wb_draw_table": {
        "x": "number",
        "y": "number",
        "width": "number",
        "height": "number",
        "data": "array",
    },
    "wb_draw_line": {
        "startX": "number",
        "startY": "number",
        "endX": "number",
        "endY": "number",
    },
    "wb_draw_code": {"language": "string", "code": "string", "x": "number", "y": "number"},
    "wb_edit_code": {"elementId": "string", "operation": "string"},
    "wb_clear": {},
    "wb_delete": {"elementId": "string"},
    "wb_close": {},
    "discussion": {"topic": "string"},
    "widget_highlight": {"target": "string"},
    "widget_setState": {"state": "object"},
    "widget_annotation": {"target": "string"},
    "widget_reveal": {"target": "string"},
}

PLAYBACK_POLICY = {
    "effect_auto_clear_ms": EFFECT_AUTO_CLEAR_MS,
    "clear_on_scene_change": True,
    "widget_state_buffer_ms": WIDGET_STATE_BUFFER_MS,
    "resume_at_action_boundary": True,
}


def _diag(
    code: str,
    path: str,
    message: str,
    *,
    segment_id: str | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "path": path,
        "message": message,
        "segment_id": segment_id,
    }


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _matches_kind(value: Any, kind: str) -> bool:
    if kind == "string":
        return isinstance(value, str)
    if kind == "number":
        return _number(value)
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "object":
        return isinstance(value, dict)
    if kind == "array":
        return isinstance(value, list)
    return False


def selector_exists_in_html(document: str, selector: str) -> bool:
    """检查交互控件选择器在生成的 HTML 中存在（支持 #id / .class / [attr="value"]）。"""
    if not _nonempty_str(document) or not _nonempty_str(selector):
        return False
    text = selector.strip()
    if re.fullmatch(r"#[A-Za-z][\w-]*", text):
        pattern = r'\bid\s*=\s*["\']' + re.escape(text[1:]) + r'["\']'
        return re.search(pattern, document) is not None
    if re.fullmatch(r"\.[A-Za-z][\w-]*", text):
        pattern = r'\bclass\s*=\s*["\'][^"\']*\b' + re.escape(text[1:]) + r"\b"
        return re.search(pattern, document) is not None
    match = re.fullmatch(
        r"\[([A-Za-z_][\w:-]*)\s*=\s*[\"']([^\"']+)[\"']\]", text
    )
    if match:
        attr, value = match.groups()
        pattern = (
            r"\b"
            + re.escape(attr)
            + r'\s*=\s*["\']'
            + re.escape(value)
            + r'["\']'
        )
        return re.search(pattern, document) is not None
    return False


# ---------------------------------------------------------------------------
# T43 plan → KPInput
# ---------------------------------------------------------------------------


def build_kp_input_from_t43_plan(
    plan: dict[str, Any],
    structure: dict[str, Any],
    target: str,
    annotations: dict[str, Any] | None = None,
    *, source_bytes: bytes | None = None,
) -> dict[str, Any]:
    """把 T43 固定版本计划中的一个 target 转为 KPInput 契约结构。"""
    if not isinstance(plan, dict) or plan.get("status") != "ok":
        raise ValueError("T43 plan is not ready (status must be ok)")
    if plan.get("schema") != "source-plan-v1":
        raise ValueError("T43 plan schema must be source-plan-v1")
    entry = next(
        (item for item in plan.get("targets", []) if item.get("target") == target),
        None,
    )
    if entry is None:
        raise ValueError(f"target not found in T43 plan: {target}")
    annotations = annotations or {}
    ann_segments = annotations.get("segments") or {}
    units = {
        str(unit.get("unit_id")): unit
        for unit in (structure.get("units") or [])
        if isinstance(unit, dict)
    }
    plan_source = plan.get("source") or {}
    source_path = plan_source.get("path")
    source_sha = plan_source.get("sha256")
    segments: list[dict[str, Any]] = []
    for index, segment in enumerate(entry.get("segments") or [], start=1):
        seg_id = str(segment.get("segment_id") or "")
        seg_source = segment.get("source") or {}
        seg_sha = seg_source.get("sha256") or source_sha
        source_refs: list[dict[str, Any]] = []
        for locator in seg_source.get("locators") or []:
            if not isinstance(locator, dict):
                continue
            item = copy.deepcopy(locator)
            item["path"] = item.get("path") or seg_source.get("path") or source_path
            item["sha256"] = seg_sha
            source_refs.append(item)
        texts: list[str] = []
        for unit_id in segment.get("main_units") or []:
            unit = units.get(str(unit_id))
            if not unit:
                continue
            text = unit.get("text")
            if isinstance(text, str) and text.strip():
                texts.append(text.strip())
        annotation = ann_segments.get(seg_id) or {}
        out: dict[str, Any] = {
            "segment_id": seg_id,
            "order": int(segment.get("order") or index),
            "title": segment.get("title") or "",
            "intent": segment.get("display_intent") or "explain",
            "sceneType": annotation.get("sceneType", "slide"),
            "sourceRefs": source_refs,
            "text": "\n\n".join(texts),
        }
        if segment.get("assets"):
            out["assets"] = copy.deepcopy(segment["assets"])
        for key in ("relations", "predictionPrompt", "feedbackRule", "interactive"):
            if key in annotation:
                out[key] = copy.deepcopy(annotation[key])
        segments.append(out)
    kp = {
        "schema": SCHEMA,
        "source": {
            "path": source_path,
            "sha256": source_sha,
        },
        "t43_plan": {
            "schema": plan.get("schema"),
            "rules_version": plan.get("rules_version"),
        },
        "target": target,
        "kp_id": annotations.get("kp_id", target),
        "title": entry.get("title") or target,
        "segments": segments,
    }
    if source_bytes is not None:
        slide.bind_figures(kp, structure, source_bytes)
    return kp


# ---------------------------------------------------------------------------
# KPInput validation
# ---------------------------------------------------------------------------


def _validate_relations(
    relations: Any,
    path: str,
    segment_id: str | None,
    diagnostics: list[dict[str, Any]],
) -> None:
    if not isinstance(relations, list) or not relations:
        diagnostics.append(
            _diag(
                "RELATION_INVALID",
                path,
                "at least one verifiable relation is required",
                segment_id=segment_id,
            )
        )
        return
    seen: set[str] = set()
    for index, relation in enumerate(relations):
        item_path = f"{path}[{index}]"
        if not isinstance(relation, dict):
            diagnostics.append(
                _diag("RELATION_INVALID", item_path, "relation must be an object", segment_id=segment_id)
            )
            continue
        rel_id = relation.get("id")
        if not _nonempty_str(rel_id):
            diagnostics.append(
                _diag("RELATION_INVALID", f"{item_path}.id", "relation id is required", segment_id=segment_id)
            )
        elif rel_id in seen:
            diagnostics.append(
                _diag("RELATION_INVALID", f"{item_path}.id", f"duplicate relation id: {rel_id}", segment_id=segment_id)
            )
        else:
            seen.add(rel_id)
        inputs = relation.get("inputs")
        if not isinstance(inputs, list) or not inputs or not all(_nonempty_str(x) for x in inputs):
            diagnostics.append(
                _diag(
                    "RELATION_INVALID",
                    f"{item_path}.inputs",
                    "relation inputs must be a non-empty string list",
                    segment_id=segment_id,
                )
            )
        for field in ("output", "rule", "observable", "check"):
            if not _nonempty_str(relation.get(field)):
                diagnostics.append(
                    _diag(
                        "RELATION_INVALID",
                        f"{item_path}.{field}",
                        f"relation {field} is required",
                        segment_id=segment_id,
                    )
                )


def _validate_prediction(
    prediction: Any,
    path: str,
    segment_id: str | None,
    diagnostics: list[dict[str, Any]],
) -> None:
    if not isinstance(prediction, dict):
        diagnostics.append(
            _diag(
                "PREDICTION_INVALID",
                path,
                "predictionPrompt must contain prompt and expected",
                segment_id=segment_id,
            )
        )
        return
    for field in ("prompt", "expected"):
        if not _nonempty_str(prediction.get(field)):
            diagnostics.append(
                _diag(
                    "PREDICTION_INVALID",
                    f"{path}.{field}",
                    f"predictionPrompt.{field} is required",
                    segment_id=segment_id,
                )
            )


def _validate_feedback(
    feedback: Any,
    path: str,
    segment_id: str | None,
    diagnostics: list[dict[str, Any]],
) -> None:
    if not _nonempty_str(feedback):
        diagnostics.append(
            _diag("FEEDBACK_INVALID", path, "feedbackRule is required", segment_id=segment_id)
        )


def _validate_variables(
    variables: Any,
    path: str,
    segment_id: str | None,
    diagnostics: list[dict[str, Any]],
) -> None:
    if not isinstance(variables, list) or not variables:
        diagnostics.append(
            _diag(
                "VARIABLE_INVALID",
                path,
                "interactive segment requires at least one variable",
                segment_id=segment_id,
            )
        )
        return
    seen: set[str] = set()
    for index, variable in enumerate(variables):
        item_path = f"{path}[{index}]"
        if not isinstance(variable, dict):
            diagnostics.append(
                _diag("VARIABLE_INVALID", item_path, "variable must be an object", segment_id=segment_id)
            )
            continue
        name = variable.get("name")
        if not _nonempty_str(name):
            diagnostics.append(
                _diag("VARIABLE_INVALID", f"{item_path}.name", "variable name is required", segment_id=segment_id)
            )
        elif name in seen:
            diagnostics.append(
                _diag("VARIABLE_INVALID", f"{item_path}.name", f"duplicate variable: {name}", segment_id=segment_id)
            )
        else:
            seen.add(name)
        low, high, step, default = (
            variable.get("min"),
            variable.get("max"),
            variable.get("step"),
            variable.get("default"),
        )
        if not (_number(low) and _number(high) and _number(step)) or low >= high or step <= 0:
            diagnostics.append(
                _diag(
                    "VARIABLE_INVALID",
                    item_path,
                    "variable requires numeric min < max and step > 0",
                    segment_id=segment_id,
                )
            )
        elif not _number(default) or default < low or default > high:
            diagnostics.append(
                _diag(
                    "VARIABLE_INVALID",
                    f"{item_path}.default",
                    "variable default must lie within [min, max]",
                    segment_id=segment_id,
                )
            )
        if "unit" in variable and not isinstance(variable.get("unit"), str):
            diagnostics.append(
                _diag("VARIABLE_INVALID", f"{item_path}.unit", "variable unit must be a string", segment_id=segment_id)
            )


def _validate_constraints(
    constraints: Any,
    path: str,
    segment_id: str | None,
    diagnostics: list[dict[str, Any]],
) -> None:
    if not isinstance(constraints, list) or not constraints:
        diagnostics.append(
            _diag(
                "CONSTRAINT_INVALID",
                path,
                "interactive segment requires at least one constraint",
                segment_id=segment_id,
            )
        )
        return
    seen: set[str] = set()
    for index, constraint in enumerate(constraints):
        item_path = f"{path}[{index}]"
        if not isinstance(constraint, dict):
            diagnostics.append(
                _diag("CONSTRAINT_INVALID", item_path, "constraint must be an object", segment_id=segment_id)
            )
            continue
        cid = constraint.get("id")
        if not _nonempty_str(cid):
            diagnostics.append(
                _diag("CONSTRAINT_INVALID", f"{item_path}.id", "constraint id is required", segment_id=segment_id)
            )
        elif cid in seen:
            diagnostics.append(
                _diag("CONSTRAINT_INVALID", f"{item_path}.id", f"duplicate constraint id: {cid}", segment_id=segment_id)
            )
        else:
            seen.add(cid)
        for field in ("rule", "description"):
            if not _nonempty_str(constraint.get(field)):
                diagnostics.append(
                    _diag(
                        "CONSTRAINT_INVALID",
                        f"{item_path}.{field}",
                        f"constraint {field} is required",
                        segment_id=segment_id,
                    )
                )


def _validate_interactive(
    spec: Any,
    path: str,
    segment_id: str,
    diagnostics: list[dict[str, Any]],
) -> None:
    if not isinstance(spec, dict):
        diagnostics.append(
            _diag("INTERACTIVE_SPEC_INVALID", path, "interactive segment requires an interactive spec", segment_id=segment_id)
        )
        return
    widget_type = spec.get("widgetType")
    if widget_type not in WIDGET_TYPES:
        diagnostics.append(
            _diag(
                "INTERACTIVE_SPEC_INVALID",
                f"{path}.widgetType",
                f"unknown widgetType: {widget_type}",
                segment_id=segment_id,
            )
        )
    document = spec.get("html")
    if not _nonempty_str(document):
        diagnostics.append(
            _diag(
                "INTERACTIVE_SPEC_INVALID",
                f"{path}.html",
                "interactive spec requires self-contained html for target checks",
                segment_id=segment_id,
            )
        )
    config = spec.get("widgetConfig")
    if config is not None:
        if not isinstance(config, dict):
            diagnostics.append(
                _diag("INTERACTIVE_SPEC_INVALID", f"{path}.widgetConfig", "widgetConfig must be an object", segment_id=segment_id)
            )
        elif config.get("type") not in WIDGET_TYPES:
            diagnostics.append(
                _diag(
                    "INTERACTIVE_SPEC_INVALID",
                    f"{path}.widgetConfig.type",
                    "widgetConfig.type must be a known widget type",
                    segment_id=segment_id,
                )
            )
        elif widget_type in WIDGET_TYPES and config.get("type") != widget_type:
            diagnostics.append(
                _diag(
                    "INTERACTIVE_SPEC_INVALID",
                    f"{path}.widgetConfig.type",
                    "widgetConfig.type must match widgetType",
                    segment_id=segment_id,
                )
            )
    _validate_variables(spec.get("variables"), f"{path}.variables", segment_id, diagnostics)
    _validate_constraints(spec.get("constraints"), f"{path}.constraints", segment_id, diagnostics)
    targets = spec.get("targets")
    if not isinstance(targets, list) or not targets or not all(_nonempty_str(t) for t in targets):
        diagnostics.append(
            _diag(
                "WIDGET_TARGET_MISSING",
                f"{path}.targets",
                "interactive spec requires a non-empty target selector list",
                segment_id=segment_id,
            )
        )
        targets = []
    elif len(set(targets)) != len(targets):
        diagnostics.append(
            _diag("WIDGET_TARGET_MISSING", f"{path}.targets", "duplicate widget targets", segment_id=segment_id)
        )
    if _nonempty_str(document):
        for index, selector in enumerate(targets):
            if _nonempty_str(selector) and not selector_exists_in_html(document, selector):
                diagnostics.append(
                    _diag(
                        "WIDGET_TARGET_MISSING",
                        f"{path}.targets[{index}]",
                        f"target selector not found in interactive html: {selector}",
                        segment_id=segment_id,
                    )
                )
    hidden = spec.get("hiddenTargets", [])
    if hidden is not None:
        if not isinstance(hidden, list) or not all(_nonempty_str(x) for x in hidden):
            diagnostics.append(
                _diag("WIDGET_TARGET_MISSING", f"{path}.hiddenTargets", "hiddenTargets must be a string list", segment_id=segment_id)
            )
        else:
            for selector in hidden:
                if selector not in targets:
                    diagnostics.append(
                        _diag(
                            "WIDGET_TARGET_MISSING",
                            f"{path}.hiddenTargets",
                            f"hidden target is not declared in targets: {selector}",
                            segment_id=segment_id,
                        )
                    )


def validate_kp_input(kp_input: dict[str, Any]) -> list[dict[str, Any]]:
    """校验 KPInput；返回结构化诊断（空列表代表可生成）。"""
    diagnostics: list[dict[str, Any]] = []
    if not isinstance(kp_input, dict):
        return [_diag("INPUT_SCHEMA_INVALID", "$", "KPInput must be an object")]
    if kp_input.get("schema") != SCHEMA:
        diagnostics.append(
            _diag("INPUT_SCHEMA_INVALID", "$.schema", f"schema must be {SCHEMA}")
        )
    source = kp_input.get("source")
    if not isinstance(source, dict) or not _nonempty_str(source.get("path")) or not _nonempty_str(source.get("sha256")):
        diagnostics.append(
            _diag("SOURCE_MISSING", "$.source", "source.path and source.sha256 are required")
        )
    if not _nonempty_str(kp_input.get("target")):
        diagnostics.append(_diag("INPUT_SCHEMA_INVALID", "$.target", "target is required"))
    if not _nonempty_str(kp_input.get("title")):
        diagnostics.append(_diag("INPUT_SCHEMA_INVALID", "$.title", "title is required"))
    segments = kp_input.get("segments")
    if not isinstance(segments, list) or not segments:
        diagnostics.append(
            _diag("SEGMENT_EMPTY", "$.segments", "at least one segment is required")
        )
        return diagnostics
    seen: set[str] = set()
    for index, segment in enumerate(segments):
        path = f"$.segments[{index}]"
        if not isinstance(segment, dict):
            diagnostics.append(_diag("INPUT_SCHEMA_INVALID", path, "segment must be an object"))
            continue
        sid = segment.get("segment_id")
        sid_text = str(sid) if _nonempty_str(sid) else None
        if not sid_text:
            diagnostics.append(_diag("INPUT_SCHEMA_INVALID", f"{path}.segment_id", "segment_id is required"))
        elif sid_text in seen:
            diagnostics.append(
                _diag("INPUT_SCHEMA_INVALID", f"{path}.segment_id", f"duplicate segment_id: {sid_text}", segment_id=sid_text)
            )
        else:
            seen.add(sid_text)
        for field in ("title", "intent"):
            if not _nonempty_str(segment.get(field)):
                diagnostics.append(
                    _diag(
                        "SEGMENT_EMPTY",
                        f"{path}.{field}",
                        f"segment {field} is required",
                        segment_id=sid_text,
                    )
                )
        if not _nonempty_str(segment.get("text")):
            diagnostics.append(
                _diag(
                    "SEGMENT_EMPTY",
                    f"{path}.text",
                    "segment text is required for native narration",
                    segment_id=sid_text,
                )
            )
        scene_type = segment.get("sceneType")
        if scene_type not in ("slide", "interactive"):
            diagnostics.append(
                _diag(
                    "INPUT_SCHEMA_INVALID",
                    f"{path}.sceneType",
                    "sceneType must be slide or interactive",
                    segment_id=sid_text,
                )
            )
        refs = segment.get("sourceRefs")
        if not isinstance(refs, list) or not refs:
            diagnostics.append(
                _diag(
                    "SOURCE_MISSING",
                    f"{path}.sourceRefs",
                    "segment requires sourceRefs from textbook source",
                    segment_id=sid_text,
                )
            )
        else:
            for ref_index, ref in enumerate(refs):
                if (
                    not isinstance(ref, dict)
                    or not _nonempty_str(ref.get("path"))
                    or not _nonempty_str(ref.get("sha256"))
                ):
                    diagnostics.append(
                        _diag(
                            "SOURCE_MISSING",
                            f"{path}.sourceRefs[{ref_index}]",
                            "sourceRef requires path and sha256",
                            segment_id=sid_text,
                        )
                    )
        _validate_relations(segment.get("relations"), f"{path}.relations", sid_text, diagnostics)
        _validate_prediction(segment.get("predictionPrompt"), f"{path}.predictionPrompt", sid_text, diagnostics)
        _validate_feedback(segment.get("feedbackRule"), f"{path}.feedbackRule", sid_text, diagnostics)
        if scene_type == "slide":
            if segment.get("interactive") is not None:
                diagnostics.append(
                    _diag(
                        "UNEXPECTED_INTERACTIVE",
                        f"{path}.interactive",
                        "slide segment must not carry interactive variables/constraints",
                        segment_id=sid_text,
                    )
                )
        elif scene_type == "interactive":
            _validate_interactive(
                segment.get("interactive"),
                f"{path}.interactive",
                sid_text or f"segments[{index}]",
                diagnostics,
            )
    return diagnostics


# ---------------------------------------------------------------------------
# Native scene generation
# ---------------------------------------------------------------------------


def _slide_canvas(
    seed: str,
    title: str,
    body_text: str,
    relations: list[dict[str, Any]],
    prediction: dict[str, Any],
    feedback_rule: str,
    *, intent="explain", assets=None,
) -> tuple[dict[str, Any], dict[str, str]]:
    ids = {
        "title": f"text_title_{_sha(seed + ':title')[:8]}",
        "body": f"text_body_{_sha(seed + ':body')[:8]}",
        "relation": f"text_relation_{_sha(seed + ':relation')[:8]}",
        "prompt": f"text_prompt_{_sha(seed + ':prompt')[:8]}",
    }
    first = relations[0]
    layout = {"table": "comparison", "list": "comparison", "experiment": "question",
              "compare": "comparison", "contrast": "comparison", "question": "question",
              "predict": "question", "derive": "derivation", "formula": "derivation",
              "derivation": "derivation"}.get(intent, "concept")
    expected = prediction.get("expected", "")
    # Use the givens for dense source extracts and worked solutions. The full
    # source stays addressable through the original segment's sourceRefs.
    body = body_text
    if first.get("inputs") and (layout in ("question", "derivation") or len(body) > 105
                                or (expected and expected.casefold() in body.casefold())):
        body = "  ·  ".join(first["inputs"])
    rows = [(title, ""), (body, "")]
    # The feedback rubric is instructor evidence, never a slide or speech cue.
    if first["rule"] or prediction["prompt"] or feedback_rule:
        rows.extend([(first["rule"], first["observable"]), (prediction["prompt"], "")])
    answer = expected and expected.casefold() in (first["rule"] + " " + first["observable"]).casefold()
    delayed = layout in ("derivation", "question") or answer
    elements = slide.compose(list(ids.values())[:len(rows)], rows, layout=layout,
                             reveal=(2,) if delayed else (),
                             image=None if layout == "question" else slide.figure(
                                 assets, expected=expected, seed=seed))
    canvas = {
        "id": f"canvas_{_sha(seed + ':canvas')[:12]}",
        "theme": {
            "shadow": {"h": 0, "v": 0, "blur": 10, "color": "#000000"},
            "outline": {"color": "#d14424", "style": "solid", "width": 2},
            "fontName": "Microsoft YaHei",
            "fontColor": "#333333",
            "themeColors": ["#5b9bd5", "#ed7d31", "#a5a5a5", "#ffc000", "#4472c4"],
            "backgroundColor": "#ffffff",
        },
        "elements": elements,
        "background": {"type": "solid", "color": "#ffffff"},
        "viewportSize": 1000,
        "viewportRatio": 0.5625,
    }
    return {"type": "slide", "canvas": canvas}, ids


def _action_id(seed: str, index: int) -> str:
    return f"act_{index:02d}_{_sha(seed + f':action:{index}')[:8]}"


def _relation_cue(relation: dict[str, Any]) -> str:
    inputs = "、".join(str(item) for item in relation.get("inputs") or [])
    return f"注意：{inputs} → {relation.get('output')}"


def _slide_actions(
    seed: str,
    relation: dict[str, Any],
    prediction: dict[str, Any],
    element_ids: dict[str, str],
) -> list[dict[str, Any]]:
    inputs = "、".join(relation["inputs"])
    output = relation["output"]
    specs = [
        {"type": "spotlight", "elementId": element_ids["title"]},
        {"type": "speech", "text": f"我们要解释的是{output}。先看看，哪些条件会影响它？"},
        {"type": "spotlight", "elementId": element_ids["body"]},
        {"type": "speech", "text": f"先找出{inputs}。你会怎样用这些信息判断结果？"},
        {"type": "laser", "elementId": element_ids["relation"]},
        {"type": "speech", "text": f"用这个关系来检验。{relation['observable']}"
         if len(relation["observable"]) <= 100 else _relation_cue(relation)},
        {"type": "spotlight", "elementId": element_ids["prompt"]},
        {
            "type": "speech",
            "text": f"{prediction['prompt']} 你能用刚才的条件说明理由吗？",
        },
    ]
    actions: list[dict[str, Any]] = []
    for index, spec in enumerate(specs):
        action = {"id": _action_id(seed, index)}
        action.update(spec)
        actions.append(action)
    return actions


def _interactive_actions(
    seed: str,
    segment: dict[str, Any],
    spec: dict[str, Any],
) -> list[dict[str, Any]]:
    raw_actions = spec.get("actions")
    if not isinstance(raw_actions, list) or not raw_actions:
        variables = spec.get("variables") or []
        targets = spec.get("targets") or []
        hidden = spec.get("hiddenTargets") or []
        default_state = {
            str(var["name"]): var["default"]
            for var in variables
            if isinstance(var, dict) and "name" in var
        }
        visible = [t for t in targets if t not in hidden]
        first_target = visible[0] if visible else None
        second_target = visible[1] if len(visible) > 1 else first_target
        raw_actions = [{"type": "speech", "text": segment.get("title") or "探索这个互动。"}]
        if first_target:
            raw_actions.append({"type": "widget_highlight", "target": first_target})
        raw_actions.append(
            {
                "type": "speech",
                "text": f"先操作并观察：{segment['predictionPrompt']['prompt']}",
            }
        )
        raw_actions.append({"type": "widget_setState", "state": default_state})
        if second_target:
            raw_actions.append({"type": "widget_annotation", "target": second_target})
        raw_actions.append({"type": "speech", "text": "比较不同状态下的结果。"})
        if hidden:
            raw_actions.append({"type": "widget_reveal", "target": hidden[0]})
            raw_actions.append({"type": "speech", "text": f"结论：{segment['predictionPrompt']['expected']}"})
        raw_actions.append({"type": "speech", "text": f"反馈：{segment['feedbackRule']}"})
    actions: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_actions):
        if not isinstance(raw, dict):
            action: dict[str, Any] = {"id": _action_id(seed, index), "type": "__invalid__"}
        else:
            action = {"id": _action_id(seed, index)}
            action.update(copy.deepcopy(raw))
        actions.append(action)
    return actions


def _build_slide_plan(
    kp_input: dict[str, Any],
    segment: dict[str, Any],
    *,
    index: int,
    total: int,
    revision: int,
    stage_id: str,
) -> dict[str, Any]:
    source = kp_input["source"]
    target = kp_input["target"]
    seg_id = segment["segment_id"]
    seg_key = f"{source['sha256']}:{SCHEMA}:{target}:{seg_id}:{revision}"
    scene_id = f"scene_{_sha(seg_key + ':scene')[:16]}"
    relation = segment["relations"][0]
    prediction = segment["predictionPrompt"]
    feedback_rule = segment["feedbackRule"]
    content, element_ids = _slide_canvas(
        seg_id,
        segment["title"],
        segment["text"],
        segment["relations"],
        prediction,
        feedback_rule,
        intent=segment.get("intent"), assets=segment.get("assets"),
    )
    actions = _slide_actions(
        seg_key,
        relation,
        prediction,
        element_ids,
    )
    scene = {
        "id": scene_id,
        "stageId": stage_id,
        "title": segment["title"],
        "order": int(segment.get("order") or index),
        "type": "slide",
        "content": content,
        "actions": actions,
    }
    evidence_action = {
        "type": "slide_walkthrough",
        "targets": list(element_ids.values()),
        "visual_actions": sum(
            1 for action in actions if action["type"] in SLIDE_VISUAL_ACTIONS
        ),
        "variables": [],
        "constraints": [],
    }
    return _pack_plan(
        kp_input,
        segment,
        scene=scene,
        evidence_action=evidence_action,
        idempotency_key=seg_key,
        revision=revision,
        index=index,
        total=total,
    )


def _build_interactive_plan(
    kp_input: dict[str, Any],
    segment: dict[str, Any],
    *,
    index: int,
    total: int,
    revision: int,
    stage_id: str,
) -> dict[str, Any]:
    source = kp_input["source"]
    target = kp_input["target"]
    seg_id = segment["segment_id"]
    seg_key = f"{source['sha256']}:{SCHEMA}:{target}:{seg_id}:{revision}"
    scene_id = f"scene_{_sha(seg_key + ':scene')[:16]}"
    spec = segment["interactive"]
    content: dict[str, Any] = {
        "type": "interactive",
        "html": spec["html"],
        "url": spec.get("url", ""),
        "widgetType": spec["widgetType"],
    }
    if isinstance(spec.get("widgetConfig"), dict):
        content["widgetConfig"] = copy.deepcopy(spec["widgetConfig"])
    actions = _interactive_actions(seg_key, segment, spec)
    scene = {
        "id": scene_id,
        "stageId": stage_id,
        "title": segment["title"],
        "order": int(segment.get("order") or index),
        "type": "interactive",
        "content": content,
        "actions": actions,
    }
    evidence_action = {
        "type": "interactive_experiment",
        "widgetType": spec["widgetType"],
        "targets": copy.deepcopy(spec.get("targets") or []),
        "hiddenTargets": copy.deepcopy(spec.get("hiddenTargets") or []),
        "variables": copy.deepcopy(spec.get("variables") or []),
        "constraints": copy.deepcopy(spec.get("constraints") or []),
    }
    return _pack_plan(
        kp_input,
        segment,
        scene=scene,
        evidence_action=evidence_action,
        idempotency_key=seg_key,
        revision=revision,
        index=index,
        total=total,
    )


def _pack_plan(
    kp_input: dict[str, Any],
    segment: dict[str, Any],
    *,
    scene: dict[str, Any],
    evidence_action: dict[str, Any],
    idempotency_key: str,
    revision: int,
    index: int,
    total: int,
) -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "rules_version": RULES_VERSION,
        "upstream_snapshot": UPSTREAM_SNAPSHOT,
        "idempotency_key": idempotency_key,
        "revision": int(revision),
        "target": kp_input["target"],
        "kp_id": kp_input.get("kp_id") or kp_input["target"],
        "segment_id": segment["segment_id"],
        "segment_index": index,
        "segment_total": total,
        "title": segment["title"],
        "intent": segment["intent"],
        "scene_type": segment["sceneType"],
        "scene_version": int(revision),
        "status": "validated",
        "scene": scene,
        "evidence": {
            "sourceRefs": copy.deepcopy(segment["sourceRefs"]),
            "relations": copy.deepcopy(segment["relations"]),
            "prediction": copy.deepcopy(segment["predictionPrompt"]),
            "action": evidence_action,
            "feedback": {"rule": segment["feedbackRule"]},
        },
        "playback_policy": copy.deepcopy(PLAYBACK_POLICY),
        "diagnostics": [],
    }


# ---------------------------------------------------------------------------
# SegmentPlan validation
# ---------------------------------------------------------------------------


def _validate_action_shape(
    action: Any,
    path: str,
    diagnostics: list[dict[str, Any]],
) -> None:
    if not isinstance(action, dict):
        diagnostics.append(_diag("SCENE_DSL_INVALID", path, "action must be an object"))
        return
    if not _nonempty_str(action.get("id")):
        diagnostics.append(_diag("SCENE_DSL_INVALID", f"{path}.id", "action id is required"))
    action_type = action.get("type")
    if action_type not in ACTION_REQUIRED_FIELDS:
        diagnostics.append(
            _diag("SCENE_DSL_INVALID", f"{path}.type", f"unknown action type: {action_type}")
        )
        return
    for field, kind in ACTION_REQUIRED_FIELDS[action_type].items():
        if field not in action:
            diagnostics.append(
                _diag(
                    "SCENE_DSL_INVALID",
                    f"{path}.{field}",
                    f"{action_type} requires `{field}`",
                )
            )
        elif not _matches_kind(action[field], kind):
            diagnostics.append(
                _diag(
                    "SCENE_DSL_INVALID",
                    f"{path}.{field}",
                    f"{action_type}.{field} must be {kind}",
                )
            )


def _validate_scene(
    plan: dict[str, Any],
    diagnostics: list[dict[str, Any]],
) -> None:
    scene = plan.get("scene")
    if not isinstance(scene, dict):
        diagnostics.append(_diag("SCENE_DSL_INVALID", "scene", "scene must be an object"))
        return
    for field in ("id", "stageId", "title"):
        if not _nonempty_str(scene.get(field)):
            diagnostics.append(
                _diag("SCENE_DSL_INVALID", f"scene.{field}", f"scene {field} is required")
            )
    if not _number(scene.get("order")):
        diagnostics.append(_diag("SCENE_DSL_INVALID", "scene.order", "scene order must be a number"))
    scene_type = scene.get("type")
    if scene_type not in ("slide", "interactive"):
        diagnostics.append(
            _diag("SCENE_DSL_INVALID", "scene.type", "scene type must be slide or interactive")
        )
        return
    if scene_type != plan.get("scene_type"):
        diagnostics.append(
            _diag("SCENE_DSL_INVALID", "scene.type", "scene.type must match scene_type")
        )
    content = scene.get("content")
    if not isinstance(content, dict):
        diagnostics.append(_diag("SCENE_DSL_INVALID", "scene.content", "scene content must be an object"))
        return
    if content.get("type") != scene_type:
        diagnostics.append(
            _diag("SCENE_DSL_INVALID", "scene.content.type", "content.type must match scene.type")
        )
    actions = scene.get("actions")
    if not isinstance(actions, list) or not actions:
        diagnostics.append(_diag("SCENE_DSL_INVALID", "scene.actions", "scene requires actions"))
        actions = []
    seen_action_ids: set[str] = set()
    for index, action in enumerate(actions):
        path = f"scene.actions[{index}]"
        _validate_action_shape(action, path, diagnostics)
        if not isinstance(action, dict):
            continue
        aid = action.get("id")
        if _nonempty_str(aid):
            if aid in seen_action_ids:
                diagnostics.append(
                    _diag("SCENE_DSL_INVALID", f"{path}.id", f"duplicate action id: {aid}")
                )
            seen_action_ids.add(aid)

    if scene_type == "slide":
        canvas = content.get("canvas")
        if not isinstance(canvas, dict):
            diagnostics.append(_diag("SCENE_DSL_INVALID", "scene.content.canvas", "slide requires canvas object"))
            return
        elements = canvas.get("elements")
        element_ids: set[str] = set()
        if elements is not None:
            if not isinstance(elements, list):
                diagnostics.append(_diag("SCENE_DSL_INVALID", "scene.content.canvas.elements", "elements must be an array"))
                elements = []
            for index, element in enumerate(elements):
                if not isinstance(element, dict) or not _nonempty_str(element.get("id")):
                    diagnostics.append(
                        _diag("SCENE_DSL_INVALID", f"scene.content.canvas.elements[{index}]", "element requires string id")
                    )
                    continue
                if element["id"] in element_ids:
                    diagnostics.append(
                        _diag("SCENE_DSL_INVALID", f"scene.content.canvas.elements[{index}].id", "duplicate element id")
                    )
                element_ids.add(element["id"])
        for index, action in enumerate(actions):
            if not isinstance(action, dict):
                continue
            action_type = action.get("type")
            if action_type in WIDGET_ACTIONS:
                diagnostics.append(
                    _diag(
                        "SLIDE_ACTION_NOT_ALLOWED",
                        f"scene.actions[{index}].type",
                        "widget actions are only allowed in interactive scenes",
                    )
                )
                continue
            if action_type not in SLIDE_ALLOWED_ACTIONS:
                diagnostics.append(
                    _diag(
                        "SLIDE_ACTION_NOT_ALLOWED",
                        f"scene.actions[{index}].type",
                        f"slide action not allowed: {action_type}",
                    )
                )
                continue
            if action_type in SLIDE_VISUAL_ACTIONS:
                target = action.get("elementId")
                if target not in element_ids:
                    diagnostics.append(
                        _diag(
                            "SLIDE_TARGET_MISSING",
                            f"scene.actions[{index}].elementId",
                            f"target element not found: {target}",
                        )
                    )
                following = actions[index + 1] if index + 1 < len(actions) else None
                if not isinstance(following, dict) or following.get("type") != "speech":
                    diagnostics.append(
                        _diag(
                            "SLIDE_ACTION_ORDER",
                            f"scene.actions[{index}]",
                            "visual action must be followed by speech",
                        )
                    )
                elif action_type == "laser":
                    if len(str(following.get("text") or "")) > LASER_MAX_SPEECH_CHARS:
                        diagnostics.append(
                            _diag(
                                "SLIDE_LASER_TOO_LONG",
                                f"scene.actions[{index}]",
                                "laser must be followed by a short speech",
                            )
                        )
                    previous = actions[index - 1] if index > 0 else None
                    if isinstance(previous, dict) and previous.get("type") == "laser":
                        diagnostics.append(
                            _diag(
                                "SLIDE_ACTION_ORDER",
                                f"scene.actions[{index}]",
                                "consecutive laser actions are not allowed",
                            )
                        )
        return

    # interactive scene
    document = content.get("html")
    if not isinstance(document, str):
        diagnostics.append(
            _diag("SCENE_DSL_INVALID", "scene.content.html", "interactive content requires html"),
        )
        document = ""
    if content.get("widgetType") not in WIDGET_TYPES:
        diagnostics.append(
            _diag("SCENE_DSL_INVALID", "scene.content.widgetType", "unknown widgetType")
        )
    config = content.get("widgetConfig")
    if config is not None:
        if not isinstance(config, dict) or config.get("type") not in WIDGET_TYPES:
            diagnostics.append(
                _diag("SCENE_DSL_INVALID", "scene.content.widgetConfig", "invalid widgetConfig")
            )
        elif content.get("widgetType") in WIDGET_TYPES and config.get("type") != content.get("widgetType"):
            diagnostics.append(
                _diag("SCENE_DSL_INVALID", "scene.content.widgetConfig.type", "widgetConfig.type must match widgetType")
            )
    evidence = plan.get("evidence") if isinstance(plan.get("evidence"), dict) else {}
    meta = evidence.get("action") if isinstance(evidence.get("action"), dict) else {}
    if meta.get("type") != "interactive_experiment":
        diagnostics.append(
            _diag("SCENE_DSL_INVALID", "evidence.action.type", "interactive plan requires interactive_experiment evidence")
        )
    _validate_variables(meta.get("variables"), "evidence.action.variables", None, diagnostics)
    _validate_constraints(meta.get("constraints"), "evidence.action.constraints", None, diagnostics)
    targets = meta.get("targets")
    hidden = meta.get("hiddenTargets") or []
    if not isinstance(targets, list) or not targets or not all(_nonempty_str(t) for t in targets):
        diagnostics.append(
            _diag("WIDGET_TARGET_MISSING", "evidence.action.targets", "interactive targets are required")
        )
        targets = []
    if not isinstance(hidden, list):
        diagnostics.append(_diag("WIDGET_TARGET_MISSING", "evidence.action.hiddenTargets", "hiddenTargets must be a list"))
        hidden = []
    for selector in targets:
        if selector not in hidden and _nonempty_str(document) and not selector_exists_in_html(document, selector):
            diagnostics.append(
                _diag("WIDGET_TARGET_MISSING", "evidence.action.targets", f"target not found in html: {selector}")
            )
    for selector in hidden:
        if selector not in targets:
            diagnostics.append(
                _diag("WIDGET_TARGET_MISSING", "evidence.action.hiddenTargets", f"hidden target not in targets: {selector}")
            )
        elif _nonempty_str(document) and not selector_exists_in_html(document, selector):
            diagnostics.append(
                _diag("WIDGET_TARGET_MISSING", "evidence.action.hiddenTargets", f"hidden target not found in html: {selector}")
            )
    variable_map = {
        str(var.get("name")): var
        for var in (meta.get("variables") or [])
        if isinstance(var, dict) and _nonempty_str(var.get("name"))
    }
    revealed: set[str] = set()
    for index, action in enumerate(actions):
        if not isinstance(action, dict):
            continue
        action_type = action.get("type")
        if action_type == "speech":
            continue
        if action_type not in WIDGET_ACTIONS:
            diagnostics.append(
                _diag(
                    "WIDGET_ACTION_NOT_ALLOWED",
                    f"scene.actions[{index}].type",
                    f"interactive action not allowed: {action_type}",
                )
            )
            continue
        if action_type == "widget_setState":
            state = action.get("state")
            if not isinstance(state, dict):
                diagnostics.append(
                    _diag("SCENE_DSL_INVALID", f"scene.actions[{index}].state", "widget_setState requires state object")
                )
                continue
            for name, value in state.items():
                if name not in variable_map:
                    diagnostics.append(
                        _diag(
                            "WIDGET_STATE_INVALID",
                            f"scene.actions[{index}].state.{name}",
                            f"state key is not a declared variable: {name}",
                        )
                    )
                elif _number(value) and (
                    value < variable_map[name].get("min", value)
                    or value > variable_map[name].get("max", value)
                ):
                    diagnostics.append(
                        _diag(
                            "WIDGET_STATE_INVALID",
                            f"scene.actions[{index}].state.{name}",
                            "state value is outside variable bounds",
                        )
                    )
            continue
        target = action.get("target")
        if target not in targets:
            diagnostics.append(
                _diag(
                    "WIDGET_TARGET_MISSING",
                    f"scene.actions[{index}].target",
                    f"widget target is not declared: {target}",
                )
            )
            continue
        if target in hidden and action_type in ("widget_highlight", "widget_annotation") and target not in revealed:
            diagnostics.append(
                _diag(
                    "WIDGET_REVEAL_ORDER",
                    f"scene.actions[{index}]",
                    f"hidden target must be revealed before {action_type}: {target}",
                )
            )
        if action_type == "widget_reveal":
            revealed.add(str(target))


def validate_scene_plan(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """校验单个 SegmentPlan 的原生场景、动作、目标与证据；返回结构化诊断。"""
    diagnostics: list[dict[str, Any]] = []
    if not isinstance(plan, dict):
        return [_diag("SCENE_DSL_INVALID", "$", "SegmentPlan must be an object")]
    if plan.get("schema") != SCHEMA:
        diagnostics.append(_diag("INPUT_SCHEMA_INVALID", "$.schema", f"schema must be {SCHEMA}"))
    if plan.get("rules_version") != RULES_VERSION:
        diagnostics.append(
            _diag("VERSION_MISMATCH", "$.rules_version", f"rules_version must be {RULES_VERSION}")
        )
    if plan.get("upstream_snapshot") != UPSTREAM_SNAPSHOT:
        diagnostics.append(
            _diag("VERSION_MISMATCH", "$.upstream_snapshot", "upstream snapshot mismatch")
        )
    if plan.get("scene_type") not in ("slide", "interactive"):
        diagnostics.append(
            _diag("INPUT_SCHEMA_INVALID", "$.scene_type", "scene_type must be slide or interactive")
        )
    if plan.get("status") not in ("draft", "validated", "rejected"):
        diagnostics.append(
            _diag("INPUT_SCHEMA_INVALID", "$.status", "status must be draft, validated or rejected")
        )
    evidence = plan.get("evidence")
    if not isinstance(evidence, dict):
        diagnostics.append(_diag("SCENE_DSL_INVALID", "evidence", "evidence is required"))
    else:
        refs = evidence.get("sourceRefs")
        if not isinstance(refs, list) or not refs:
            diagnostics.append(_diag("SOURCE_MISSING", "evidence.sourceRefs", "sourceRefs are required"))
        _validate_relations(evidence.get("relations"), "evidence.relations", plan.get("segment_id"), diagnostics)
        _validate_prediction(evidence.get("prediction"), "evidence.prediction", plan.get("segment_id"), diagnostics)
        feedback = evidence.get("feedback")
        rule = feedback.get("rule") if isinstance(feedback, dict) else None
        _validate_feedback(rule, "evidence.feedback.rule", plan.get("segment_id"), diagnostics)
        if not isinstance(evidence.get("action"), dict):
            diagnostics.append(_diag("SCENE_DSL_INVALID", "evidence.action", "action evidence is required"))
    if plan.get("playback_policy") != PLAYBACK_POLICY:
        diagnostics.append(
            _diag(
                "SCENE_DSL_INVALID",
                "playback_policy",
                "playback_policy must preserve native 5s auto-clear, scene-change clear and 300ms widget buffer",
            )
        )
    _validate_scene(plan, diagnostics)
    return diagnostics


# ---------------------------------------------------------------------------
# Generation entry point
# ---------------------------------------------------------------------------


def generate_scene_plans(
    kp_input: dict[str, Any],
    *,
    revision: int = 1,
    previous: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """生成一个 target 下全部 segment 的 SegmentPlan。

    输入或场景校验失败时，只记录该 segment 的诊断并回退到 previous 中同 segment
    的 validated 版本；未验证的新场景不会进入 `plans`。
    """
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise ValueError("revision must be a positive integer")
    source = kp_input.get("source") if isinstance(kp_input, dict) else None
    source_sha = source.get("sha256", "") if isinstance(source, dict) else ""
    target = kp_input.get("target", "") if isinstance(kp_input, dict) else ""
    target_key = f"{source_sha}:{SCHEMA}:{target}:{revision}"
    result: dict[str, Any] = {
        "schema": SCHEMA,
        "rules_version": RULES_VERSION,
        "revision": revision,
        "idempotency_key": target_key,
        "target": target,
        "kp_id": kp_input.get("kp_id", target) if isinstance(kp_input, dict) else target,
        "ok": False,
        "plans": [],
        "rejected": [],
        "fallbacks": [],
    }
    diagnostics = validate_kp_input(kp_input)
    root_diags = [d for d in diagnostics if not d.get("segment_id")]
    if root_diags:
        result["rejected"].append({"segment_id": None, "diagnostics": root_diags})
        return result
    by_segment: dict[str, list[dict[str, Any]]] = {}
    for diag in diagnostics:
        by_segment.setdefault(str(diag.get("segment_id")), []).append(diag)
    previous_map = {
        str(plan.get("segment_id")): plan
        for plan in (previous or [])
        if isinstance(plan, dict)
        and plan.get("status") == "validated"
        and plan.get("schema") == SCHEMA
    }
    segments = kp_input["segments"]
    total = len(segments)
    stage_id = f"stage_{_sha(f'{source_sha}:{SCHEMA}:{target}')[:16]}"
    for index, segment in enumerate(segments, start=1):
        seg_id = str(segment.get("segment_id")) if isinstance(segment, dict) else ""
        seg_diags = list(by_segment.get(seg_id, []))
        if not seg_diags:
            try:
                if segment["sceneType"] == "interactive":
                    plan = _build_interactive_plan(
                        kp_input,
                        segment,
                        index=index,
                        total=total,
                        revision=revision,
                        stage_id=stage_id,
                    )
                else:
                    plan = _build_slide_plan(
                        kp_input,
                        segment,
                        index=index,
                        total=total,
                        revision=revision,
                        stage_id=stage_id,
                    )
            except Exception as exc:  # noqa: BLE001 - 失败必须定位到 segment
                seg_diags = [
                    _diag(
                        "SCENE_GENERATION_FAILED",
                        "$",
                        f"scene generation failed: {exc}",
                        segment_id=seg_id or None,
                    )
                ]
                plan = None
            if plan is not None:
                seg_diags = validate_scene_plan(plan)
        else:
            plan = None
        if seg_diags:
            result["rejected"].append(
                {"segment_id": seg_id or None, "diagnostics": seg_diags}
            )
            fallback = previous_map.get(seg_id)
            if fallback is not None:
                result["plans"].append(copy.deepcopy(fallback))
                result["fallbacks"].append(
                    {
                        "segment_id": seg_id,
                        "from_revision": fallback.get("revision"),
                        "diagnostic_codes": sorted({d["code"] for d in seg_diags}),
                    }
                )
            continue
        assert plan is not None
        result["plans"].append(plan)
    result["ok"] = not result["rejected"]
    return result


def resume_from_breakpoint(
    plan: dict[str, Any], action_index: int
) -> dict[str, Any]:
    """按动作级断点恢复：返回从 action_index 开始的剩余动作（不重放已播动作）。"""
    actions = (plan.get("scene") or {}).get("actions")
    if not isinstance(actions, list) or not actions:
        raise ValueError("plan has no actions")
    if not isinstance(action_index, int) or isinstance(action_index, bool):
        raise ValueError("action_index must be an integer")
    if action_index < 0 or action_index >= len(actions):
        raise ValueError("action_index out of range")
    scene = plan["scene"]
    return {
        "scene_id": scene["id"],
        "scene_version": plan.get("scene_version"),
        "action_index": action_index,
        "remaining_actions": copy.deepcopy(actions[action_index:]),
    }


def validate_playback_sequence(plans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """播放/切页/暂停恢复的纯状态自动检查。

    检查场景顺序、动作 id 唯一性、断点范围与动作级恢复、切页清除策略。
    真正的 Runtime 渲染/触摸/移动端页面仍由 maic-09 验收，不以本函数代替。
    """
    diagnostics: list[dict[str, Any]] = []
    if not isinstance(plans, list) or not plans:
        return [_diag("SCENE_DSL_INVALID", "$.plans", "at least one plan is required")]
    seen_scenes: set[str] = set()
    seen_actions: set[str] = set()
    orders: list[int] = []
    for index, plan in enumerate(plans):
        path = f"plans[{index}]"
        if not isinstance(plan, dict) or not isinstance(plan.get("scene"), dict):
            diagnostics.append(_diag("SCENE_DSL_INVALID", path, "plan scene is required"))
            continue
        scene = plan["scene"]
        scene_id = scene.get("id")
        if scene_id in seen_scenes:
            diagnostics.append(
                _diag("SCENE_DSL_INVALID", f"{path}.scene.id", "duplicate scene id")
            )
        seen_scenes.add(str(scene_id))
        order = scene.get("order")
        if not isinstance(order, int) or isinstance(order, bool) or order < 1:
            diagnostics.append(
                _diag("SCENE_DSL_INVALID", f"{path}.scene.order", "scene order must be a positive integer")
            )
        else:
            orders.append(order)
        if not isinstance(plan.get("scene_version"), int) or plan.get("scene_version") < 1:
            diagnostics.append(
                _diag("VERSION_MISMATCH", f"{path}.scene_version", "scene_version must be a positive integer")
            )
        if plan.get("playback_policy") != PLAYBACK_POLICY:
            diagnostics.append(
                _diag("SCENE_DSL_INVALID", f"{path}.playback_policy", "playback_policy mismatch")
            )
        actions = scene.get("actions")
        if not isinstance(actions, list) or not actions:
            diagnostics.append(_diag("SCENE_DSL_INVALID", f"{path}.scene.actions", "actions are required"))
            continue
        for action in actions:
            aid = action.get("id") if isinstance(action, dict) else None
            if not _nonempty_str(aid):
                continue
            if aid in seen_actions:
                diagnostics.append(
                    _diag("SCENE_DSL_INVALID", f"{path}.scene.actions", f"duplicate action id across scenes: {aid}")
                )
            seen_actions.add(aid)
        # 断点覆盖每个动作边界；暂停在任意动作后可从下一动作恢复，不重复已播动作。
        for action_index in range(len(actions)):
            try:
                resumed = resume_from_breakpoint(plan, action_index)
            except ValueError as exc:
                diagnostics.append(
                    _diag("SCENE_DSL_INVALID", f"{path}.scene.actions[{action_index}]", str(exc))
                )
                continue
            if resumed["remaining_actions"] != actions[action_index:]:
                diagnostics.append(
                    _diag("SCENE_DSL_INVALID", f"{path}.scene.actions[{action_index}]", "resume mismatch")
                )
        if plan.get("playback_policy", {}).get("clear_on_scene_change") is not True:
            diagnostics.append(
                _diag("SCENE_DSL_INVALID", f"{path}.playback_policy.clear_on_scene_change", "page switch must clear effects")
            )
    if orders and orders != sorted(orders):
        diagnostics.append(
            _diag("SCENE_DSL_INVALID", "$.plans", "scene orders must be strictly increasing")
        )
    return diagnostics


def load_annotations(path: str | Path) -> dict[str, Any]:
    """读取 T43 segment 标注 fixture（测试/CLI 辅助）。"""
    import json

    return json.loads(Path(path).read_text(encoding="utf-8"))
