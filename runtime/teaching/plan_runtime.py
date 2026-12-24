"""Project a stored, validated source plan into runtime context and segments."""
from __future__ import annotations

import json
from typing import Any

KIND_MAP = {
    "eyebrow": 0,
    "heading": 1,
    "paragraph": 2,
    "note": 3,
    "list_item": 2,
    "equation": 6,
    "table": 7,
    "figure": 3,
}


class PlanUnavailable(RuntimeError):
    """The fixed plan version cannot be projected; caller falls back safely."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _preview(text: str, limit: int = 100) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


def session_plan(
    plan_row: dict[str, Any],
    kp: dict[str, Any],
    *,
    repos: Any = None,
    strategy: int = 0,
    cycle: int = 0,
) -> dict[str, Any]:
    """Build context_pack material and runtime explain segments for one KP."""
    plan = plan_row.get("plan")
    structure = plan_row.get("structure")
    if not isinstance(plan, dict) or not isinstance(structure, dict):
        raise PlanUnavailable("plan_json_invalid")
    if plan.get("status") != "ok" or structure.get("status") != "ok":
        raise PlanUnavailable("plan_not_ok")
    target = str(kp.get("anchor") or "")
    if not target:
        raise PlanUnavailable("target_missing")
    target_plan = next(
        (t for t in plan.get("targets", []) if isinstance(t, dict) and t.get("target") == target),
        None,
    )
    if target_plan is None:
        raise PlanUnavailable("target_missing")
    plan_segments = target_plan.get("segments") or []
    if not isinstance(plan_segments, list) or not plan_segments:
        raise PlanUnavailable("segments_missing")
    units = {
        str(unit.get("unit_id")): unit
        for unit in structure.get("units", [])
        if isinstance(unit, dict) and unit.get("unit_id")
    }

    selected_units: list[dict[str, Any]] = []
    seen_units: set[str] = set()
    runtime_segments: list[dict[str, Any]] = []
    for index, plan_segment in enumerate(plan_segments, 1):
        if not isinstance(plan_segment, dict):
            raise PlanUnavailable("segment_invalid")
        main_ids = [str(uid) for uid in (plan_segment.get("main_units") or [])]
        context_ids = [str(uid) for uid in (plan_segment.get("context_units") or [])]
        if not main_ids:
            raise PlanUnavailable("main_units_missing")
        for uid in main_ids + context_ids:
            unit = units.get(uid)
            if unit is None:
                raise PlanUnavailable("unit_missing")
            if unit.get("visibility") != "student" or unit.get("role") != "content":
                raise PlanUnavailable("solution_or_unavailable_reference")
            if uid not in seen_units:
                seen_units.add(uid)
                selected_units.append(unit)
        main_orders = [int(units[uid]["order"]) for uid in main_ids]
        context_orders = [int(units[uid]["order"]) for uid in context_ids if uid in units]
        block_ids = sorted(set(main_orders + context_orders))
        title = str(plan_segment.get("title") or target_plan.get("title") or target)
        segment_id = str(plan_segment.get("segment_id") or f"{target}:seg:{index}")
        runtime_segments.append({
            "segment_id": segment_id,
            "title": title,
            "goal": str(plan_segment.get("goal") or f"讲清「{_preview(title, 60)}」"),
            "display_intent": plan_segment.get("display_intent"),
            "block_ids": block_ids,
            "main_block_ids": main_orders,
            "context_block_ids": context_orders,
            "plan_order": int(plan_segment.get("order") or index),
            "plan_version_id": int(plan_row.get("id") or 0),
            "asset_unit_ids": [
                str(asset.get("unit_id"))
                for asset in (plan_segment.get("assets") or [])
                if isinstance(asset, dict) and asset.get("unit_id")
            ],
        })
    if not selected_units:
        raise PlanUnavailable("units_missing")

    selected_units.sort(key=lambda unit: int(unit.get("order") or 0))
    blocks: list[dict[str, Any]] = []
    equations: list[dict[str, Any]] = []
    figure_units: list[dict[str, Any]] = []
    for ordinal, unit in enumerate(selected_units, 1):
        order = int(unit.get("order") or 0)
        text = str(unit.get("text") or "")
        kind = str(unit.get("kind") or "paragraph")
        if kind in {"heading", "eyebrow"}:
            title = text
        else:
            title = _preview(text, 60)
        payload = {
            "source_unit_id": unit["unit_id"],
            "kind": kind,
            "variant": unit.get("variant"),
        }
        blocks.append({
            "id": order,
            "knowledge_point_id": kp.get("id"),
            "kp_id": kp.get("id"),
            "code": f"su:{unit['unit_id']}",
            "ordinal": ordinal,
            "kind": KIND_MAP.get(kind, 2),
            "text": text,
            "title": title or _preview(text, 60) or f"第 {ordinal} 段",
            "tex": None,
            "payload": json.dumps(payload, ensure_ascii=False),
            "equation_id": None,
            "unit_kind": kind,
            "visibility": "student",
        })
        if kind == "equation":
            equations.append({
                "id": order,
                "knowledge_point_id": kp.get("id"),
                "kp_id": kp.get("id"),
                "block_id": order,
                "format": 0,
                "body": text,
                "plain": text,
                "alt_text": str((unit.get("content") or {}).get("title") or "") or None,
                "text": text,
            })
        elif kind == "figure":
            figure_units.append(unit)

    # Map source figure units to existing reviewed visual rows by target order;
    # if no reviewed asset exists the figure caption/text stays in the blocks.
    visuals: list[dict[str, Any]] = []
    db_visuals: list[dict[str, Any]] = []
    content_repo = getattr(repos, "content", None)
    if content_repo is not None and kp.get("id") is not None:
        try:
            db_visuals = list(content_repo.visuals(int(kp["id"])) or [])
        except Exception:
            db_visuals = []
    db_visuals.sort(key=lambda row: (int(row.get("ordinal") or 0), int(row.get("id") or 0)))
    # Source figure order includes figures inside examples/questions/solutions;
    # align all target figures to reviewed visual rows before selecting plan units
    # so a plan figure never steals another figure's asset by index.
    all_target_figures = sorted(
        [
            unit for unit in structure.get("units", [])
            if isinstance(unit, dict)
            and unit.get("kind") == "figure"
            and unit.get("target") == target
        ],
        key=lambda unit: int(unit.get("order") or 0),
    )
    visual_by_unit: dict[str, dict[str, Any]] = {}
    for unit, row in zip(all_target_figures, db_visuals):
        item = dict(row)
        item["block_id"] = int(unit.get("order") or 0)
        item["description"] = row.get("description") or unit.get("text") or ""
        item["kp_id"] = kp.get("id")
        visual_by_unit[str(unit.get("unit_id"))] = item
    for unit in figure_units:
        item = visual_by_unit.get(str(unit.get("unit_id")))
        if item is not None:
            visuals.append(dict(item))

    version_id = int(plan_row.get("id") or 0)
    plan_info = {
        "mode": "versioned",
        "capability": "structured",
        "version_id": version_id,
        "plan_key": plan_row.get("plan_key"),
        "rules_version": plan_row.get("rules_version"),
        "language": plan_row.get("language"),
        "source_sha256": plan_row.get("source_sha256"),
        "structure_sha256": plan_row.get("structure_sha256"),
        "asset_version": plan_row.get("asset_version"),
        "target": target,
    }
    plan_key = f"{kp.get('id')}:{int(strategy)}:{int(cycle)}:plan:{version_id}:{target}"
    return {
        "blocks": blocks,
        "equations": equations,
        "visuals": visuals,
        "segments": runtime_segments,
        "plan": plan_info,
        "explain_plan_key": plan_key,
        "target": target,
    }


def ordered_fallback_segments(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Safe original-order reading fallback when a fixed plan cannot be used."""
    ordered = sorted(
        [b for b in blocks if isinstance(b, dict) and b.get("id") is not None],
        key=lambda b: int(b.get("ordinal") or 0),
    )
    return [{
        "segment_id": "ordered:0",
        "title": "按原文顺序阅读",
        "goal": "按原文顺序阅读本节教材",
        "block_ids": [int(b["id"]) for b in ordered],
        "fallback": "ordered",
    }]
