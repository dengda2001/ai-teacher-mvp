"""Deterministic default lesson plan builder and validator (T43.2).

Consumes T43.1 source units (``source-units-v1``) and produces ordered
explanation segments (``source-plan-v1``) without any model call. The plan
only controls explanation boundaries: main teaching content belongs to
exactly one segment, while repeated context references and visual assets do
not count as duplicate teaching.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from app.source_units import align_legacy

PLAN_SCHEMA = "source-plan-v1"
CHECK_SCHEMA = "source-plan-check-v1"
RULES_VERSION = "default-plan-v1"

CONTAINER_KINDS = {"section", "list", "block", "experiment", "example", "question", "solution"}
EXCLUDED_ANCESTORS = {"example", "question", "solution"}
NON_EXPLANATION_KINDS = {"example", "question", "solution"}

LIST_STAGE_CHARS = 600
LIST_STAGE_MAX_ITEMS = 4
EXPERIMENT_STAGE_CHARS = 1600


def _by_id(structure: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {unit["unit_id"]: unit for unit in structure.get("units", [])}


def _ancestors(unit: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    parent_id = unit.get("parent")
    seen: set[str] = set()
    while parent_id and parent_id not in seen:
        seen.add(parent_id)
        parent = by_id.get(parent_id)
        if parent is None:
            break
        result.append(parent)
        parent_id = parent.get("parent")
    return result


def _is_in_excluded(unit: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> bool:
    if unit["kind"] in EXCLUDED_ANCESTORS or unit["role"] == "solution":
        return True
    return any(a["kind"] in EXCLUDED_ANCESTORS or a["role"] == "solution" for a in _ancestors(unit, by_id))


def is_teachable(unit: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> bool:
    """Student-visible body content that can be placed in the shared explanation plan."""
    if unit["kind"] in CONTAINER_KINDS:
        return False
    if not unit.get("target"):
        return False
    if unit["visibility"] != "student" or unit["role"] != "content":
        return False
    if _is_in_excluded(unit, by_id):
        return False
    if not str(unit.get("text") or "").strip():
        return False
    return True


def _section_targets(structure: dict[str, Any]) -> list[dict[str, Any]]:
    sections = [unit for unit in structure.get("units", []) if unit["kind"] == "section"]
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for section in sections:
        target = section.get("target") or section.get("anchor")
        if not target or target in seen:
            continue
        seen.add(target)
        result.append({
            "target": target,
            "title": str((section.get("content") or {}).get("title") or target),
            "section_unit": section,
        })
    return result


def teachable_units_for_target(
    structure: dict[str, Any], target: str | None = None
) -> list[dict[str, Any]]:
    by_id = _by_id(structure)
    result = []
    for unit in structure.get("units", []):
        if target is not None and unit.get("target") != target:
            continue
        if is_teachable(unit, by_id):
            result.append(unit)
    return result


def _nearest_experiment(unit: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> str | None:
    for ancestor in _ancestors(unit, by_id):
        if ancestor["kind"] == "experiment":
            return ancestor["unit_id"]
    return None


def _is_heading(unit: dict[str, Any]) -> bool:
    return unit["kind"] in {"heading", "eyebrow"}


def _group_units(
    structure: dict[str, Any], target: str, units: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Aggregate by original boundaries: heading starts a group, experiment stays whole."""
    by_id = _by_id(structure)
    groups: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    def close() -> None:
        nonlocal current
        if current and current["units"]:
            groups.append(current)
        current = None

    for unit in units:
        experiment_id = _nearest_experiment(unit, by_id)
        if experiment_id is not None:
            if current is None or current.get("experiment_id") != experiment_id:
                close()
                current = {"unit_ids": [], "units": [], "experiment_id": experiment_id, "kind": "experiment"}
            current["units"].append(unit)
            continue
        if current is not None and current.get("experiment_id") is not None:
            close()
        if _is_heading(unit):
            has_body = current is not None and any(not _is_heading(u) for u in current["units"])
            if current is None or has_body:
                close()
                current = {"unit_ids": [], "units": [], "experiment_id": None, "kind": "normal"}
            current["units"].append(unit)
            continue
        if current is None:
            current = {"unit_ids": [], "units": [], "experiment_id": None, "kind": "normal"}
        current["units"].append(unit)
    close()

    # A heading-only group belongs with the next body group (or previous body
    # if it is trailing) in the same target; never leave a short title alone.
    merged: list[dict[str, Any]] = []
    pending_headings: list[dict[str, Any]] = []
    for group in groups:
        body_units = [u for u in group["units"] if not _is_heading(u)]
        if not body_units:
            pending_headings.extend(group["units"])
            continue
        if pending_headings:
            if group.get("experiment_id") is None:
                group["units"] = pending_headings + group["units"]
            else:
                merged.append({"units": sorted(pending_headings, key=lambda u: u["order"]), "experiment_id": None, "kind": "normal"})
            pending_headings = []
        merged.append(group)
    if pending_headings:
        if merged and merged[-1].get("experiment_id") is None:
            merged[-1]["units"].extend(pending_headings)
        else:
            merged.append({"units": sorted(pending_headings, key=lambda u: u["order"]), "experiment_id": None, "kind": "normal"})
    for group in merged:
        group["units"].sort(key=lambda u: u["order"])
    return merged


def _split_list_chunks(items: list[dict[str, Any]], *, max_chars: int, max_items: int) -> list[list[dict[str, Any]]]:
    chunks: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    size = 0
    for item in items:
        item_size = len(str(item.get("text") or ""))
        would_exceed = current and (
            len(current) >= max_items or size + item_size > max_chars
        )
        if would_exceed:
            chunks.append(current)
            current = []
            size = 0
        current.append(item)
        size += item_size
    if current:
        chunks.append(current)
    return chunks


def _stage_groups(structure: dict[str, Any], group: dict[str, Any]) -> list[dict[str, Any]]:
    """Split long experiment/list groups at safe item boundaries only."""
    units: list[dict[str, Any]] = list(group["units"])
    if not units:
        return []
    by_id = _by_id(structure)
    is_experiment = group.get("experiment_id") is not None
    total_chars = sum(len(str(u.get("text") or "")) for u in units)
    if is_experiment and total_chars <= EXPERIMENT_STAGE_CHARS:
        return [{"units": units, "context_units": [], "base_units": units}]

    runs: list[tuple[int, int]] = []
    index = 0
    while index < len(units):
        if units[index]["kind"] != "list_item":
            index += 1
            continue
        parent_id = units[index].get("parent") or ""
        start = index
        while index < len(units) and units[index]["kind"] == "list_item" and (units[index].get("parent") or "") == parent_id:
            index += 1
        runs.append((start, index))
    split_by_start: dict[int, tuple[int, list[list[dict[str, Any]]]]] = {}
    for start, end in runs:
        items = units[start:end]
        total = sum(len(str(u.get("text") or "")) for u in items)
        if not is_experiment and total <= LIST_STAGE_CHARS and len(items) <= LIST_STAGE_MAX_ITEMS:
            continue
        chunks = _split_list_chunks(items, max_chars=LIST_STAGE_CHARS, max_items=LIST_STAGE_MAX_ITEMS)
        if len(chunks) > 1:
            split_by_start[start] = (end, chunks)
    if not split_by_start:
        return [{"units": units, "context_units": [], "base_units": units}]

    stages_units: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    first_chunk = True
    i = 0
    while i < len(units):
        if i in split_by_start:
            end, chunks = split_by_start[i]
            for chunk in chunks:
                if first_chunk:
                    current.extend(chunk)
                    first_chunk = False
                else:
                    if current:
                        stages_units.append(current)
                    current = list(chunk)
            i = end
            continue
        current.append(units[i])
        i += 1
    if current:
        stages_units.append(current)

    first_stage = stages_units[0]
    if is_experiment:
        context_candidates = [u for u in first_stage if u["kind"] != "list_item"]
    else:
        context_candidates = [
            u for u in first_stage
            if u["kind"] in {"heading", "eyebrow", "figure"}
        ]
    first_ids = {u["unit_id"] for u in first_stage}
    result: list[dict[str, Any]] = []
    for index, stage_units in enumerate(stages_units):
        stage_units = sorted(stage_units, key=lambda u: u["order"])
        if not stage_units:
            continue
        if index == 0:
            context_ids: list[str] = []
        else:
            main_ids = {u["unit_id"] for u in stage_units}
            context_ids = [
                u["unit_id"] for u in context_candidates
                if u["unit_id"] in first_ids and u["unit_id"] not in main_ids
            ]
        result.append({"units": stage_units, "context_units": context_ids, "base_units": units})
    return result or [{"units": units, "context_units": [], "base_units": units}]


def _figure_assets(units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    assets: list[dict[str, Any]] = []
    seen: set[str] = set()
    for unit in units:
        if unit["kind"] != "figure" or unit["unit_id"] in seen:
            continue
        seen.add(unit["unit_id"])
        content = unit.get("content") or {}
        media = content.get("media") or []
        kinds = sorted({str(m.get("kind") or "figure") for m in media})
        assets.append({
            "unit_id": unit["unit_id"],
            "kind": kinds[0] if len(kinds) == 1 else ("mixed" if kinds else "figure"),
            "kinds": kinds,
            "available": bool(content.get("available")),
            "title": _preview(unit.get("text") or "", 120),
            "locator": {
                "path": unit["locator"]["path"],
                "line": unit["locator"]["line"],
                "column": unit["locator"]["column"],
                "element": unit["locator"]["element"],
            },
        })
    return assets


def _preview(text: str, limit: int = 80) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _intent(units: list[dict[str, Any]], by_id: dict[str, dict[str, Any]]) -> str:
    if any(_nearest_experiment(u, by_id) for u in units):
        return "experiment"
    kinds = Counter(u["kind"] for u in units)
    if kinds["table"] and not kinds["list_item"]:
        return "table"
    if kinds["figure"] and not kinds["list_item"]:
        return "figure"
    if kinds["equation"] and not kinds["list_item"]:
        return "formula"
    if kinds["list_item"]:
        return "list"
    return "explain"


def _group_title(
    structure: dict[str, Any],
    group_units: list[dict[str, Any]],
    section_title: str,
) -> str:
    by_id = _by_id(structure)
    headings = [u for u in group_units if u["kind"] == "heading"]
    if headings:
        return _preview(headings[0]["text"], 100)
    # Look at a context heading when the heading lives in an earlier stage.
    for unit in group_units:
        for ref in unit.get("references") or []:
            target = by_id.get(ref.get("unit_id") or "")
            if target and target["kind"] == "heading":
                return _preview(target["text"], 100)
    if section_title:
        return _preview(section_title, 100)
    if group_units:
        return _preview(group_units[0]["text"], 100)
    return "段"


def _build_target_segments(
    structure: dict[str, Any],
    target_info: dict[str, Any],
    units: list[dict[str, Any]],
    *,
    plan_diagnostics: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    target = target_info["target"]
    section_title = target_info["title"]
    by_id = _by_id(structure)
    source = structure["source"]
    raw_groups = _group_units(structure, target, units)
    segments: list[dict[str, Any]] = []
    for raw_group in raw_groups:
        stages = _stage_groups(structure, raw_group)
        base_title = _group_title(structure, raw_group["units"], section_title)
        total_stages = len(stages)
        for stage_index, stage in enumerate(stages, 1):
            main_units = [u for u in stage["units"] if is_teachable(u, by_id)]
            if not main_units:
                continue
            main_ids = [u["unit_id"] for u in main_units]
            context_ids: list[str] = []
            for context_id in stage.get("context_units") or []:
                ctx_unit = by_id.get(context_id)
                if ctx_unit is None or not is_teachable(ctx_unit, by_id):
                    continue
                if ctx_unit.get("target") != target:
                    plan_diagnostics.append({
                        "code": "cross_target_context_ignored",
                        "message": "忽略跨目标的上下文引用",
                        "target": target,
                        "unit_id": context_id,
                    })
                    continue
                if context_id not in main_ids and context_id not in context_ids:
                    context_ids.append(context_id)
            # Explicit references attached to main units (figures or other teachable units).
            for unit in main_units:
                for ref in unit.get("references") or []:
                    ref_id = ref.get("unit_id")
                    if not ref_id:
                        continue
                    ref_unit = by_id.get(ref_id)
                    if ref_unit is None:
                        continue
                    if ref_unit.get("target") != target:
                        plan_diagnostics.append({
                            "code": "cross_target_reference_ignored",
                            "message": "忽略跨目标的来源引用",
                            "target": target,
                            "unit_id": unit["unit_id"],
                            "reference": ref_id,
                        })
                        continue
                    if not is_teachable(ref_unit, by_id):
                        continue
                    if ref_id not in main_ids and ref_id not in context_ids:
                        context_ids.append(ref_id)
            context_units = [by_id[cid] for cid in context_ids]
            asset_units = [u for u in main_units if u["kind"] == "figure"] + [
                u for u in context_units if u["kind"] == "figure"
            ]
            title = base_title if total_stages == 1 else f"{base_title} ({stage_index}/{total_stages})"
            locator_rows = [
                {
                    "unit_id": u["unit_id"],
                    "role": "main",
                    "path": source.get("path"),
                    "line": u["locator"]["line"],
                    "column": u["locator"]["column"],
                    "element": u["locator"]["element"],
                }
                for u in main_units
            ] + [
                {
                    "unit_id": u["unit_id"],
                    "role": "context",
                    "path": source.get("path"),
                    "line": u["locator"]["line"],
                    "column": u["locator"]["column"],
                    "element": u["locator"]["element"],
                }
                for u in context_units
            ]
            segments.append({
                "segment_id": f"{target}:seg:{len(segments) + 1}",
                "target": target,
                "order": len(segments) + 1,
                "title": title,
                "display_intent": _intent(main_units, by_id),
                "main_units": main_ids,
                "context_units": context_ids,
                "assets": _figure_assets(asset_units),
                "source": {
                    "path": source.get("path"),
                    "sha256": source.get("sha256"),
                    "locators": locator_rows,
                },
                "legacy_block_ids": [],
                "diagnostics": [],
            })
    return segments


def _plan_targets(
    structure: dict[str, Any],
    *,
    plan_diagnostics: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id = _by_id(structure)
    targets: list[dict[str, Any]] = []
    for target_info in _section_targets(structure):
        target = target_info["target"]
        teachable = [
            u for u in structure.get("units", [])
            if u.get("target") == target and is_teachable(u, by_id)
        ]
        if not teachable:
            continue
        segments = _build_target_segments(
            structure, target_info, teachable, plan_diagnostics=plan_diagnostics,
        )
        targets.append({
            "target": target,
            "title": target_info["title"],
            "segments": segments,
            "diagnostics": [],
        })
    return targets


def _attach_legacy_mapping(
    structure: dict[str, Any],
    plan: dict[str, Any],
    legacy: dict[str, Any],
    *,
    available_assets: Any = None,
) -> None:
    alignment = align_legacy(structure, legacy, available_assets=available_assets)
    by_id = _by_id(structure)
    unit_to_legacy: dict[str, list[str]] = defaultdict(list)
    mapping_rows: list[dict[str, Any]] = []
    for row in alignment.get("mapping", []):
        item = row["legacy"]
        if item.get("collection") != "blocks":
            continue
        legacy_id = str(item.get("id") or "")
        mapping_rows.append({
            "legacy_id": legacy_id,
            "target": item.get("target"),
            "kind": item.get("kind"),
            "match": row["match"],
            "units": list(row["units"]),
        })
        for unit_id in row["units"]:
            unit_to_legacy[unit_id].append(legacy_id)
        mapped = by_id.get(row["units"][0]) if row["units"] else None
        if mapped and mapped["kind"] == "list":
            for child_id in mapped.get("children", []):
                unit_to_legacy[child_id].append(legacy_id)
    for target_plan in plan.get("targets", []):
        for segment in target_plan.get("segments", []):
            ids: list[str] = []
            for unit_id in list(segment["main_units"]) + list(segment["context_units"]):
                for legacy_id in unit_to_legacy.get(unit_id, []):
                    if legacy_id not in ids:
                        ids.append(legacy_id)
            segment["legacy_block_ids"] = ids
    plan["legacy"] = {"status": alignment.get("status"), "blocks": mapping_rows}


def _fallback_plan(
    structure: dict[str, Any],
    *,
    errors: list[dict[str, Any]],
) -> dict[str, Any]:
    by_id = _by_id(structure)
    source = structure.get("source", {})
    targets: list[dict[str, Any]] = []
    for target_info in _section_targets(structure):
        target = target_info["target"]
        teachable = [
            u for u in structure.get("units", [])
            if u.get("target") == target and is_teachable(u, by_id)
        ]
        if not teachable:
            continue
        segments = []
        for index, unit in enumerate(teachable, 1):
            segments.append({
                "segment_id": f"{target}:seg:{index}",
                "target": target,
                "order": index,
                "title": _preview(unit.get("text") or target_info["title"], 100),
                "display_intent": _intent([unit], by_id),
                "main_units": [unit["unit_id"]],
                "context_units": [],
                "assets": _figure_assets([unit] if unit["kind"] == "figure" else []),
                "source": {
                    "path": source.get("path"),
                    "sha256": source.get("sha256"),
                    "locators": [{
                        "unit_id": unit["unit_id"],
                        "role": "main",
                        "path": source.get("path"),
                        "line": unit["locator"]["line"],
                        "column": unit["locator"]["column"],
                        "element": unit["locator"]["element"],
                    }],
                },
                "legacy_block_ids": [],
                "diagnostics": [],
            })
        targets.append({
            "target": target,
            "title": target_info["title"],
            "segments": segments,
            "diagnostics": [{"code": "fallback_original_order"}],
        })
    return {
        "schema": PLAN_SCHEMA,
        "rules_version": RULES_VERSION,
        "status": "ok",
        "reason": None,
        "source": source,
        "targets": targets,
        "diagnostics": [{
            "code": "plan_fallback_original_order",
            "severity": "warning",
            "message": "默认分组未通过校验，按原文顺序安全回退为逐单元分段",
            "errors": errors[:20],
        }],
        "summary": _summary(targets),
    }


def _summary(targets: list[dict[str, Any]]) -> dict[str, Any]:
    segments = [s for t in targets for s in t.get("segments", [])]
    return {
        "targets": len(targets),
        "segments": len(segments),
        "main_units": sum(len(s.get("main_units") or []) for s in segments),
        "context_references": sum(len(s.get("context_units") or []) for s in segments),
        "assets": sum(len(s.get("assets") or []) for s in segments),
    }


def build_default_plan(
    structure: dict[str, Any],
    *,
    legacy: dict[str, Any] | None = None,
    available_assets: Any = None,
    rules_version: str = RULES_VERSION,
) -> dict[str, Any]:
    """Build the default plan with zero model calls. Deterministic for one structure."""
    if structure.get("status") != "ok":
        return {
            "schema": PLAN_SCHEMA,
            "rules_version": rules_version,
            "status": "degraded",
            "reason": structure.get("reason"),
            "source": structure.get("source", {}),
            "targets": [],
            "diagnostics": list(structure.get("diagnostics", [])),
            "summary": _summary([]),
        }
    plan_diagnostics: list[dict[str, Any]] = []
    targets = _plan_targets(structure, plan_diagnostics=plan_diagnostics)
    plan: dict[str, Any] = {
        "schema": PLAN_SCHEMA,
        "rules_version": rules_version,
        "status": "ok",
        "reason": None,
        "source": structure.get("source", {}),
        "targets": targets,
        "diagnostics": plan_diagnostics + list(structure.get("diagnostics", [])),
        "summary": _summary(targets),
    }
    check = validate_default_plan(plan, structure)
    if not check["valid"]:
        plan = _fallback_plan(structure, errors=check["errors"])
        check = validate_default_plan(plan, structure)
        if legacy is not None:
            _attach_legacy_mapping(structure, plan, legacy, available_assets=available_assets)
        plan["diagnostics"].append({
            "code": "post_fallback_valid",
            "valid": check["valid"],
            "remaining_errors": len(check["errors"]),
        })
        return plan
    if legacy is not None:
        _attach_legacy_mapping(structure, plan, legacy, available_assets=available_assets)
    return plan


# ---------------------------------------------------------------------------
# Validator
# ---------------------------------------------------------------------------

def _solution_like(unit: dict[str, Any], by_id: dict[str, dict[str, Any]]) -> bool:
    if unit["visibility"] == "teacher" or unit["kind"] == "solution" or unit["role"] == "solution":
        return True
    return any(
        a["kind"] == "solution" or a["role"] == "solution" or a["visibility"] == "teacher"
        for a in _ancestors(unit, by_id)
    )


def validate_default_plan(
    plan: dict[str, Any],
    structure: dict[str, Any],
    *,
    legacy_alignment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate a default plan against source structure. Returns locatable errors."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    def err(code: str, message: str, **extra: Any) -> None:
        entry = {"code": code, "message": message}
        entry.update(extra)
        errors.append(entry)

    def warn(code: str, message: str, **extra: Any) -> None:
        entry = {"code": code, "message": message}
        entry.update(extra)
        warnings.append(entry)

    if structure.get("status") != "ok":
        err(
            "structure_degraded",
            "原文结构已降级，不能校验或执行默认计划",
            reason=structure.get("reason"),
            diagnostics=list(structure.get("diagnostics", [])),
        )
        return _check_result(errors, warnings, {}, 0, 0, 0)
    if plan.get("schema") != PLAN_SCHEMA:
        err("invalid_schema", "计划 schema 不符", expected=PLAN_SCHEMA, actual=plan.get("schema"))
    if plan.get("status") != "ok":
        err(
            "plan_degraded",
            "计划未处于可执行状态",
            reason=plan.get("reason"),
            diagnostics=list(plan.get("diagnostics", [])),
        )
        return _check_result(errors, warnings, {}, 0, 0, 0)

    by_id = _by_id(structure)
    teachable_by_target: dict[str, list[dict[str, Any]]] = {}
    for unit in structure.get("units", []):
        if is_teachable(unit, by_id):
            teachable_by_target.setdefault(unit.get("target"), []).append(unit)
    teachable_ids = {u["unit_id"] for units in teachable_by_target.values() for u in units}
    teachable_order = {u["unit_id"]: u["order"] for units in teachable_by_target.values() for u in units}
    known_targets = {t["target"] for t in _section_targets(structure)}
    source = plan.get("source") or {}
    if source.get("sha256") != (structure.get("source") or {}).get("sha256"):
        err("source_mismatch", "计划来源摘要与原文不一致", expected=(structure.get("source") or {}).get("sha256"), actual=source.get("sha256"))

    seen_segment_ids: set[str] = set()
    seen_plan_targets: set[str] = set()
    seen_main_global: dict[str, str] = {}
    covered_by_target: dict[str, set[str]] = defaultdict(set)
    last_main_order_by_target: dict[str, int] = {}
    stats = Counter()

    for target_entry in plan.get("targets", []) or []:
        if not isinstance(target_entry, dict):
            err("invalid_target", "target 条目不是对象")
            continue
        target = target_entry.get("target")
        if target not in known_targets:
            err("unknown_target", "计划目标不在原文结构中", target=target)
            continue
        if target in seen_plan_targets:
            err("duplicate_target", "同一目标在计划中重复出现", target=target)
        seen_plan_targets.add(target)
        segments = target_entry.get("segments")
        if not isinstance(segments, list):
            err("invalid_segments", "segments 必须为列表", target=target)
            continue
        for segment_index, segment in enumerate(segments, 1):
            if not isinstance(segment, dict):
                err("invalid_segment", "segment 不是对象", target=target)
                continue
            segment_id = str(segment.get("segment_id") or "")
            if not segment_id:
                err("missing_segment_id", "缺少 segment_id", target=target)
            elif segment_id in seen_segment_ids:
                err("duplicate_segment_id", "segment_id 重复", target=target, segment_id=segment_id)
            seen_segment_ids.add(segment_id)
            if segment.get("target") != target:
                err("cross_target_segment", "segment.target 与所属目标不一致", target=target, segment_id=segment_id, segment_target=segment.get("target"))
            if segment.get("order") not in (None, segment_index):
                err("segment_order_mismatch", "segment.order 与位置不一致", target=target, segment_id=segment_id, order=segment.get("order"))
            stats["segments"] += 1
            main_units = segment.get("main_units")
            if not isinstance(main_units, list) or not main_units:
                err("empty_segment", "讲解段没有主讲单元", target=target, segment_id=segment_id)
                main_units = []
            context_units = segment.get("context_units") or []
            if not isinstance(context_units, list):
                err("invalid_context_units", "context_units 必须为列表", target=target, segment_id=segment_id)
                context_units = []
            stats["main_units"] += len(main_units)
            stats["context_refs"] += len(context_units)

            # Main units: exist, target, teachable, order, uniqueness, solution leakage.
            previous_order = last_main_order_by_target.get(target, 0)
            for unit_id in main_units:
                unit = by_id.get(unit_id)
                if unit is None:
                    err("unknown_unit", "主讲单元不存在", target=target, segment_id=segment_id, unit_id=unit_id)
                    continue
                if unit.get("target") != target:
                    err("cross_target_unit", "主讲单元属于其他目标", target=target, segment_id=segment_id, unit_id=unit_id, unit_target=unit.get("target"))
                if _solution_like(unit, by_id):
                    err("solution_reference", "主讲引用未公开解答", target=target, segment_id=segment_id, unit_id=unit_id)
                elif unit_id not in teachable_ids:
                    err("not_teachable_unit", "主讲单元不是可教正文", target=target, segment_id=segment_id, unit_id=unit_id, kind=unit.get("kind"), visibility=unit.get("visibility"))
                if unit_id in seen_main_global:
                    err("duplicate_main_unit", "主讲单元重复归属", target=target, segment_id=segment_id, unit_id=unit_id, first_segment=seen_main_global[unit_id])
                    continue
                seen_main_global[unit_id] = segment_id
                order = teachable_order.get(unit_id, unit.get("order", 0))
                if order <= previous_order:
                    err("out_of_order", "主讲单元未按原文顺序排列", target=target, segment_id=segment_id, unit_id=unit_id, order=order, previous_order=previous_order)
                else:
                    previous_order = order
                if unit.get("target") == target and unit_id in teachable_ids:
                    covered_by_target[target].add(unit_id)
            if main_units:
                last_main_order_by_target[target] = max(last_main_order_by_target.get(target, 0), previous_order)

            # Context units: allowed to repeat across segments; never teacher/solution.
            for unit_id in context_units:
                unit = by_id.get(unit_id)
                if unit is None:
                    err("unknown_unit", "上下文单元不存在", target=target, segment_id=segment_id, unit_id=unit_id)
                    continue
                if unit.get("target") != target:
                    err("cross_target_unit", "上下文单元属于其他目标", target=target, segment_id=segment_id, unit_id=unit_id, unit_target=unit.get("target"))
                if _solution_like(unit, by_id):
                    err("solution_reference", "上下文引用未公开解答", target=target, segment_id=segment_id, unit_id=unit_id)
                elif unit_id not in teachable_ids:
                    err("not_teachable_unit", "上下文单元不是可教正文", target=target, segment_id=segment_id, unit_id=unit_id, kind=unit.get("kind"), visibility=unit.get("visibility"))

            # Assets: must correspond to an available figure in this segment/target.
            assets = segment.get("assets")
            if not isinstance(assets, list):
                err("invalid_assets", "assets 必须为列表", target=target, segment_id=segment_id)
                assets = []
            asset_ids: list[str] = []
            for asset in assets:
                if not isinstance(asset, dict):
                    err("wrong_image", "图示条目不是对象", target=target, segment_id=segment_id)
                    continue
                unit_id = asset.get("unit_id")
                unit = by_id.get(unit_id)
                if unit is None:
                    err("wrong_image", "图示单元不存在", target=target, segment_id=segment_id, unit_id=unit_id, reason="unknown_unit")
                    continue
                if _solution_like(unit, by_id):
                    err("solution_reference", "图示引用未公开解答", target=target, segment_id=segment_id, unit_id=unit_id)
                    err("wrong_image", "图示不能来自解答或例题内容", target=target, segment_id=segment_id, unit_id=unit_id, reason="solution")
                if unit.get("kind") != "figure":
                    err("wrong_image", "素材单元不是图示", target=target, segment_id=segment_id, unit_id=unit_id, reason="not_figure", kind=unit.get("kind"))
                if unit.get("target") != target:
                    err("wrong_image", "图示属于其他目标", target=target, segment_id=segment_id, unit_id=unit_id, reason="cross_target", unit_target=unit.get("target"))
                if unit.get("visibility") != "student" or unit.get("role") != "content" or not (unit.get("content") or {}).get("available"):
                    err("wrong_image", "图示不可用或未公开", target=target, segment_id=segment_id, unit_id=unit_id, reason="unavailable")
                if unit_id not in main_units and unit_id not in context_units:
                    err("wrong_image", "图示未挂在本段主讲或上下文", target=target, segment_id=segment_id, unit_id=unit_id, reason="not_in_segment")
                if unit_id in asset_ids:
                    err("duplicate_asset", "同一图示在本段重复列出", target=target, segment_id=segment_id, unit_id=unit_id)
                asset_ids.append(unit_id)
            for unit_id in list(main_units) + list(context_units):
                unit = by_id.get(unit_id)
                if unit is None or unit.get("kind") != "figure":
                    continue
                if _solution_like(unit, by_id) or not (unit.get("content") or {}).get("available"):
                    continue
                if unit_id not in asset_ids:
                    err("missing_asset", "段内图示未登记素材", target=target, segment_id=segment_id, unit_id=unit_id)

    # Full coverage and safe missing report.
    for target in sorted(teachable_by_target):
        expected = teachable_by_target[target]
        if not expected:
            continue
        plan_target_present = any(
            isinstance(t, dict) and t.get("target") == target for t in plan.get("targets", []) or []
        )
        covered = covered_by_target.get(target, set())
        for unit in expected:
            if unit["unit_id"] in covered:
                continue
            missing_entry: dict[str, Any] = {
                "code": "missing_unit",
                "message": "可教单元未被计划覆盖",
                "target": target,
                "unit_id": unit["unit_id"],
                "kind": unit.get("kind"),
                "order": unit.get("order"),
                "plan_target_present": plan_target_present,
            }
            errors.append(missing_entry)

    if legacy_alignment is not None and legacy_alignment.get("status") == "ok":
        planned_units = set(seen_main_global) | {
            uid for target_entry in plan.get("targets", []) or []
            if isinstance(target_entry, dict)
            for segment in target_entry.get("segments", []) or []
            if isinstance(segment, dict)
            for uid in segment.get("context_units") or []
        }
        def mapped_to_plan(unit_id: str) -> bool:
            if unit_id in planned_units:
                return True
            unit = by_id.get(unit_id)
            if unit is None:
                return False
            if unit.get("kind") == "list":
                return any(child in planned_units for child in unit.get("children", []))
            return False

        for row in legacy_alignment.get("mapping", []):
            item = row.get("legacy", {})
            if item.get("collection") != "blocks":
                continue
            if not any(mapped_to_plan(uid) for uid in row.get("units") or []):
                warn(
                    "legacy_block_unmapped",
                    "旧讲义块未映射到计划中的来源单元",
                    legacy_id=item.get("id"),
                    target=item.get("target"),
                )

    return _check_result(
        errors, warnings,
        {t: len(covered_by_target.get(t, set())) for t in teachable_by_target},
        len(teachable_ids), stats["main_units"], stats["segments"],
        context_refs=stats["context_refs"],
    )


def _check_result(
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    covered: dict[str, int],
    teachable: int,
    main_units: int,
    segments: int,
    *,
    context_refs: int = 0,
) -> dict[str, Any]:
    return {
        "schema": CHECK_SCHEMA,
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "stats": {
            "teachable_units": teachable,
            "main_units": main_units,
            "segments": segments,
            "context_refs": context_refs,
            "covered_by_target": covered,
        },
    }


# ---------------------------------------------------------------------------
# Readable diff
# ---------------------------------------------------------------------------

def diff_plans(baseline: dict[str, Any], candidate: dict[str, Any]) -> list[str]:
    """Return readable lines describing segment-level differences between two plans."""
    lines: list[str] = []

    def index(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for target in plan.get("targets", []) or []:
            for segment in target.get("segments", []) or []:
                result[f"{target.get('target')}:{segment.get('order')}"] = {
                    "target": target.get("target"),
                    "title": segment.get("title"),
                    "main": list(segment.get("main_units") or []),
                    "context": list(segment.get("context_units") or []),
                    "assets": [a.get("unit_id") for a in segment.get("assets") or [] if isinstance(a, dict)],
                    "intent": segment.get("display_intent"),
                }
        return result

    before = index(baseline)
    after = index(candidate)
    for key in sorted(set(before) | set(after), key=lambda k: (str(k).split(":")[0], int(str(k).split(":")[-1]) if str(k).split(":")[-1].isdigit() else 0, k)):
        if key not in before:
            lines.append(f"+ {key} | {after[key]['title']} | main={len(after[key]['main'])}")
            continue
        if key not in after:
            lines.append(f"- {key} | {before[key]['title']} | main={len(before[key]['main'])}")
            continue
        old, new = before[key], after[key]
        changes = []
        if old["title"] != new["title"]:
            changes.append(f"title: {old['title']!r} -> {new['title']!r}")
        if old["intent"] != new["intent"]:
            changes.append(f"intent: {old['intent']} -> {new['intent']}")
        if old["main"] != new["main"]:
            changes.append(f"main: {len(old['main'])} -> {len(new['main'])} units")
        if old["context"] != new["context"]:
            changes.append(f"context: {len(old['context'])} -> {len(new['context'])} refs")
        if old["assets"] != new["assets"]:
            changes.append(f"assets: {old['assets']} -> {new['assets']}")
        if changes:
            lines.append(f"~ {key} | " + "; ".join(changes))
    if not lines:
        lines.append("(no differences)")
    return lines


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _load_structure(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="build a default plan from a source-units JSON")
    build.add_argument("structure", type=Path)
    build.add_argument("--target", default=None)
    build.add_argument("--lesson-struct", type=Path, default=None)
    build.add_argument("--anchor", action="append", default=[])
    build.add_argument("--output", type=Path, default=None)
    build.add_argument("--check-output", type=Path, default=None)

    check = sub.add_parser("validate", help="validate a plan against a source-units JSON")
    check.add_argument("structure", type=Path)
    check.add_argument("plan", type=Path)
    check.add_argument("--output", type=Path, default=None)

    diff = sub.add_parser("diff", help="print readable differences between two plans")
    diff.add_argument("baseline", type=Path)
    diff.add_argument("candidate", type=Path)

    args = parser.parse_args(argv)
    if args.command == "build":
        structure = _load_structure(args.structure)
        legacy = None
        if args.lesson_struct:
            from app.source_units import legacy_from_lesson_struct
            legacy = legacy_from_lesson_struct(
                json.loads(args.lesson_struct.read_text(encoding="utf-8")),
                anchors=args.anchor or None,
            )
        plan = build_default_plan(structure, legacy=legacy)
        check_result = validate_default_plan(plan, structure)
        if args.target:
            plan["targets"] = [t for t in plan.get("targets", []) if t.get("target") == args.target]
            plan["summary"] = _summary(plan["targets"])
        payload: dict[str, Any] = {"plan": plan, "check": check_result}
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        if args.output:
            args.output.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.check_output:
            args.check_output.write_text(json.dumps(check_result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not args.output and not args.check_output:
            print(text)
        elif not args.output and args.check_output:
            print(text)
        return 0 if check_result["valid"] else 1
    if args.command == "validate":
        result = validate_default_plan(_load_structure(args.plan), _load_structure(args.structure))
        text = json.dumps(result, ensure_ascii=False, indent=2)
        if args.output:
            args.output.write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
        return 0 if result["valid"] else 1
    if args.command == "diff":
        lines = diff_plans(_load_structure(args.baseline), _load_structure(args.candidate))
        print("\n".join(lines))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(_main())
