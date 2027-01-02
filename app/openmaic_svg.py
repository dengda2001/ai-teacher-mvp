"""Compile source-bound visual plans into isolated native diagram previews."""
from __future__ import annotations

from copy import deepcopy
import json
import re

from app import openmaic_guided_board as board
from app import openmaic_visual_plan as visual
from app.openmaic_new_book import _json, _sha

TEMPLATE = board.TEMPLATE_PATH.with_name("visual_plan.template.html")


def _reading_ms(text):
    """Match OpenMAIC de331b9 lib/choreography/timing.ts at 1× (JS UTF-16 length)."""
    length = len(text.encode("utf-16-le")) // 2
    cjk = len(re.findall("[一-鿿㐀-䶿぀-ゟ゠-ヿ가-힯]", text))
    return max(2000, length * 150 if cjk > length * .3 else len(text.split()) * 240)


def _opening_targets(spec):
    """Only prepaint the initial group of known facts, never future states."""
    if spec["mode"] not in ("static", "highlight") or spec["steps"][0]["phase"] != "explain":
        return []
    given = {obj["id"] for obj in spec["objects"] if obj["role"] == "given"}
    targets = []
    for action in spec["steps"][0]["actions"]:
        if action["type"] != "show" or action["target"] not in given:
            break
        targets.append(action["target"])
    return targets


def build_plan(intro_plan, spec, context):
    """Compile a preview only. The caller retains the original intro and review status."""
    visual.validate_spec(spec, context)
    source = context.get("source_sha")
    if not isinstance(source, str) or not re.fullmatch("[0-9a-f]{64}", source):
        raise ValueError("source_sha")
    if intro_plan.get("kp_id") != spec["kp_id"] or intro_plan.get("role") != "intro":
        raise ValueError("anchor_mismatch")
    template = TEMPLATE.read_text(encoding="utf-8")
    if any(template.count(key) != 1 for key in ("__PLAN_JSON__", "__TARGET_HTML__")):
        raise ValueError("template_contract")
    context_hash, spec_hash = _sha(_json(context)), _sha(_json(spec))
    captions = [unit["text"] for unit in context["teacher_script"]]
    timeline = [dict(speech_index=i, duration_ms=_reading_ms(text)) for i, text in enumerate(captions)]
    version = _sha(_json([context_hash, spec_hash, _sha(template), timeline]))
    interaction = "svg-" + _sha(_json([intro_plan["scene"]["stageId"], version]))[:16]
    targets = [f"{interaction}-{version}-{i}" for i in range(len(spec["steps"]))]
    payload = dict(planVersion=version, interactionId=interaction, language=context["language"],
                   targets=targets, objects=spec["objects"], steps=spec["steps"],
                   captions=captions, timeline=timeline, opening=_opening_targets(spec))
    data = json.dumps(payload, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c")
    spans = "".join(f'<span id="{name}" hidden></span>' for name in targets)
    document = template.replace("__TARGET_HTML__", spans).replace("__PLAN_JSON__", data)
    actions = []
    for target, unit in zip(targets, context["teacher_script"]):
        actions.extend([{"type": "widget_reveal", "target": "#" + target},
                        {"type": "speech", "text": unit["text"]}])
    metadata = dict(schema=visual.SCHEMA, component="visual-plan", source_sha=source,
                    source_refs=deepcopy(spec["source_refs"]), context_sha256=context_hash,
                    spec_sha256=spec_hash, template_sha256=_sha(template), parts=len(targets),
                    planVersion=version, interactionId=interaction, timeline=timeline)
    selectors = ["#board-progress", *("#" + name for name in targets)]
    plan = board.interactive_plan(intro_plan, intro_plan["scene"]["title"], document, actions,
                                  selectors, metadata)
    plan["scene"]["id"] = "scene_" + interaction
    return plan


def preview(course, spec, context):
    """Reject stale source/script bindings. Never mutate or publish a course."""
    try:
        target = context["kp"]["target"]
        if visual.build_context(course, target, context["language"]) != context:
            raise ValueError("context_mismatch")
        intro = next(p for p in course["plans"] if p.get("kp_id") == target and p.get("role") == "intro")
        return {"status": "preview", "plan": build_plan(intro, spec, context)}
    except (ValueError, KeyError, TypeError, AttributeError, StopIteration, OSError) as exc:
        return {"status": "fallback", "fallback": "retain_original",
                "errors": [str(exc) if type(exc) is ValueError else type(exc).__name__]}
