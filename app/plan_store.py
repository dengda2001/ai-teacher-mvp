"""Shared source structure snapshots and reusable default plans (T43.3).

Reuse key inputs: textbook source digest, structure digest, rules/strategy
version (source-units schema + default-plan rules + runtime plan rules),
reviewed visual asset version, and language. One current plan version exists
per chapter; sessions bind a fixed plan_version_id and never carry per-student
or transient working state in the shared plan.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from app.lesson_plan import RULES_VERSION as DEFAULT_PLAN_RULES_VERSION
from app.lesson_plan import build_default_plan, is_teachable, validate_default_plan
from app.source_units import (
    SCHEMA as STRUCTURE_SCHEMA,
    legacy_from_db_rows,
    read_source_structure,
)
from infra.sqlite.plan_store import ensure_plan_schema

ROOT = Path(__file__).resolve().parents[1]
PLAN_RUNTIME_RULES_VERSION = "plan-runtime-v1"
DEFAULT_LANGUAGE = "en"
DEFAULT_SOURCE_ROOTS = (
    ROOT / "data" / "source" / "new-book",
    ROOT / "data" / "source",
)


def _now_ms() -> int:
    return int(time.time() * 1000)


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def structure_digest(structure: dict[str, Any]) -> str:
    payload = {
        "schema": structure.get("schema"),
        "status": structure.get("status"),
        "source_sha256": (structure.get("source") or {}).get("sha256"),
        "units": structure.get("units") or [],
        "diagnostics": structure.get("diagnostics") or [],
    }
    return _sha256(_canonical(payload))


def current_rules_version() -> str:
    """Compose source-structure, default-plan and runtime projection versions."""
    return f"{STRUCTURE_SCHEMA}+{DEFAULT_PLAN_RULES_VERSION}+{PLAN_RUNTIME_RULES_VERSION}"


def compute_asset_version(conn: sqlite3.Connection, chapter_id: int) -> str:
    rows = conn.execute(
        "SELECT code, ordinal, kind, renderer, description, path, knowledge_point_id "
        "FROM visual WHERE chapter_id=? ORDER BY ordinal, id",
        (chapter_id,),
    ).fetchall()
    payload = [
        {
            "code": row[0],
            "ordinal": row[1],
            "kind": row[2],
            "renderer": row[3],
            "description": row[4],
            "path": row[5],
            "kp": row[6],
        }
        for row in rows
    ]
    return _sha256(_canonical(payload))


def compute_plan_key(
    *,
    chapter_id: int,
    source_sha256: str,
    structure_sha256: str,
    rules_version: str,
    asset_version: str,
    language: str,
) -> str:
    return _sha256(
        _canonical(
            {
                "chapter_id": chapter_id,
                "source_sha256": source_sha256,
                "structure_sha256": structure_sha256,
                "rules_version": rules_version,
                "asset_version": asset_version,
                "language": language,
            }
        )
    )


def resolve_source_path(
    rel_path: str | None, *, source_root: Path | str | None = None
) -> Path | None:
    if not rel_path:
        return None
    rel = str(rel_path).lstrip("/")
    roots: list[Path] = []
    if source_root is not None:
        roots.append(Path(source_root))
    roots.extend(DEFAULT_SOURCE_ROOTS)
    roots.append(ROOT)
    for root in roots:
        candidate = root / rel
        try:
            resolved = candidate.resolve()
            resolved.relative_to(root.resolve())
        except (ValueError, OSError):
            continue
        if resolved.is_file():
            return resolved
    return None


def legacy_bundle_from_db(conn: sqlite3.Connection, chapter_id: int) -> dict[str, Any]:
    rows = conn.execute(
        """SELECT b.id, b.code, b.ordinal, b.kind, b.text, b.payload,
                  b.knowledge_point_id, k.anchor AS kp_anchor
           FROM lesson_block b
           JOIN knowledge_point k ON k.id = b.knowledge_point_id
           WHERE k.chapter_id=? ORDER BY k.ordinal, b.ordinal, b.id""",
        (chapter_id,),
    ).fetchall()
    anchors = {int(row[6]): row[7] for row in rows}
    # Use integer block ids as legacy ids so runtime segments can reference the
    # real lesson_block rows when a legacy mapping is present.
    legacy_rows = [
        {
            "id": int(row[0]),
            "code": str(row[1] or row[0]),
            "kind": row[3],
            "text": row[4],
            "payload": row[5],
            "kp_id": int(row[6]),
        }
        for row in rows
    ]
    return legacy_from_db_rows(legacy_rows, kp_anchors={k: v for k, v in anchors.items()})


def teaching_blocks_from_structure(
    structure: dict[str, Any],
    chapter_code: str,
    knowledge_points: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build generic legacy-compatible teaching blocks from source units.

    Used only when an export/review snapshot lacks lesson_blocks for a target.
    Content is read from T43.1 source units (student-visible body only); no
    chapter-specific rules, no answers/solutions, and source locators are kept
    in each block payload for traceability.
    """
    if structure.get("status") != "ok":
        return []
    units = structure.get("units") or []
    by_id = {str(u.get("unit_id")): u for u in units if isinstance(u, dict)}
    kind_map = {
        "eyebrow": 0,
        "heading": 1,
        "paragraph": 2,
        "note": 3,
        "list_item": 2,
        "figure": 3,
        "equation": 6,
        "table": 7,
    }
    result: list[dict[str, Any]] = []
    for kp in knowledge_points:
        kp_id = str(kp.get("id") or "")
        anchor = str(kp.get("anchor") or "")
        if not kp_id or not anchor or kp_id != f"{chapter_code}#{anchor}":
            continue
        target_units = [
            u for u in units
            if isinstance(u, dict) and u.get("target") == anchor and is_teachable(u, by_id)
        ]
        target_units.sort(key=lambda u: int(u.get("order") or 0))
        ordinal = 0
        for unit in target_units:
            text = str(unit.get("text") or "")
            if not text.strip():
                continue
            ordinal += 1
            kind = str(unit.get("kind") or "paragraph")
            result.append({
                "id": f"{chapter_code}:{anchor}:su{unit.get('order')}",
                "chapter_id": chapter_code,
                "knowledge_point_id": kp_id,
                "ordinal": ordinal,
                "kind": kind_map.get(kind, 2),
                "text": text,
                "source_origin": "source-units-fallback",
                "structure_path": unit.get("unit_id"),
                "locator": unit.get("locator"),
                "unit_kind": kind,
            })
    return result


def register_chapter_plan(
    conn: sqlite3.Connection,
    chapter_id: int,
    structure: dict[str, Any] | None = None,
    *,
    source_path: Path | str | None = None,
    source_root: Path | str | None = None,
    expected_sha256: str | None = None,
    rules_version: str | None = None,
    language: str = DEFAULT_LANGUAGE,
    asset_version: str | None = None,
    now_ms: int | None = None,
    build: bool = True,
) -> dict[str, Any]:
    """Register a source structure snapshot and (re)use/build its current plan."""
    ensure_plan_schema(conn)
    if structure is None:
        path: Path | None
        if source_path is not None:
            path = Path(source_path)
        else:
            row = conn.execute(
                "SELECT rel_path FROM chapter WHERE id=?", (chapter_id,)
            ).fetchone()
            rel_path = row[0] if row is not None else None
            path = resolve_source_path(rel_path, source_root=source_root)
        if path is None or not path.exists():
            return {
                "plan_version_id": None,
                "mode": "legacy_limited",
                "capability": "limited",
                "reason": "source_missing",
            }
        structure = read_source_structure(
            path,
            root=ROOT if path.resolve().is_relative_to(ROOT) else path.parent,
            expected_sha256=expected_sha256,
        )
    if structure.get("status") != "ok":
        return {
            "plan_version_id": None,
            "mode": "legacy_limited",
            "capability": "limited",
            "reason": structure.get("reason") or "structure_degraded",
            "diagnostics": structure.get("diagnostics") or [],
        }
    source = structure.get("source") or {}
    source_sha = str(source.get("sha256") or "")
    struct_sha = structure_digest(structure)
    schema_version = str(structure.get("schema") or STRUCTURE_SCHEMA)
    now = _now_ms() if now_ms is None else int(now_ms)
    structure_json = _canonical(structure)
    started_tx = not conn.in_transaction
    if started_tx:
        conn.execute("BEGIN IMMEDIATE")
    try:
        snap = _insert_snapshot(
            conn,
            chapter_id=chapter_id,
            source_path=str(source.get("path") or ""),
            source_sha256=source_sha,
            structure_sha256=struct_sha,
            schema_version=schema_version,
            structure_json=structure_json,
            now_ms=now,
        )
        if started_tx:
            conn.commit()
    except Exception:
        if started_tx:
            conn.rollback()
        raise
    if not build:
        return {
            "plan_version_id": None,
            "snapshot_id": int(snap["id"]),
            "mode": "snapshot_only",
            "capability": "structured",
        }
    version = ensure_current_plan(
        conn,
        chapter_id,
        snapshot=snap,
        rules_version=rules_version,
        language=language,
        asset_version=asset_version,
        now_ms=now,
    )
    if version is None:
        return {
            "plan_version_id": None,
            "snapshot_id": int(snap["id"]),
            "mode": "legacy_limited",
            "capability": "limited",
            "reason": "plan_invalid",
        }
    return {
        "plan_version_id": int(version["id"]),
        "snapshot_id": int(snap["id"]),
        "plan_key": version["plan_key"],
        "rules_version": version["rules_version"],
        "asset_version": version["asset_version"],
        "language": version["language"],
        "mode": "structured",
        "capability": "structured",
    }


def _insert_snapshot(
    conn: sqlite3.Connection,
    *,
    chapter_id: int,
    source_path: str,
    source_sha256: str,
    structure_sha256: str,
    schema_version: str,
    structure_json: str,
    now_ms: int,
) -> dict[str, Any]:
    conn.execute(
        "UPDATE source_structure_snapshot SET is_current=0 "
        "WHERE chapter_id=? AND is_current=1",
        (chapter_id,),
    )
    conn.execute(
        """INSERT OR IGNORE INTO source_structure_snapshot(
            chapter_id, source_path, source_sha256, structure_sha256,
            schema_version, structure_json, is_current, created_at
        ) VALUES (?,?,?,?,?,?,1,?)""",
        (
            chapter_id, source_path, source_sha256, structure_sha256,
            schema_version, structure_json, now_ms,
        ),
    )
    row = conn.execute(
        """SELECT * FROM source_structure_snapshot
           WHERE chapter_id=? AND source_sha256=? AND structure_sha256=?
             AND schema_version=?""",
        (chapter_id, source_sha256, structure_sha256, schema_version),
    ).fetchone()
    if row is None:
        raise RuntimeError("source structure snapshot 写入失败")
    snapshot_id = int(row["id"] if isinstance(row, (dict, sqlite3.Row)) else row[0])
    conn.execute(
        "UPDATE source_structure_snapshot SET is_current=1 WHERE id=?",
        (snapshot_id,),
    )
    refreshed = _get_snapshot(conn, snapshot_id)
    if refreshed is None:
        raise RuntimeError("source structure snapshot 读取失败")
    return refreshed


def _find_version(conn: sqlite3.Connection, chapter_id: int, plan_key: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM lesson_plan_version WHERE chapter_id=? AND plan_key=?",
        (chapter_id, plan_key),
    ).fetchone()
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    if isinstance(row, dict):
        return dict(row)
    # Fallback for tuple rows (custom row factories).
    names = ["id", "chapter_id", "snapshot_id", "plan_key", "source_sha256",
             "structure_sha256", "rules_version", "asset_version", "language",
             "plan_sha256", "plan_json", "is_current", "created_at"]
    return dict(zip(names, row))


def _get_version_by_id(conn: sqlite3.Connection, version_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM lesson_plan_version WHERE id=?", (version_id,)
    ).fetchone()
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    if isinstance(row, dict):
        return dict(row)
    names = ["id", "chapter_id", "snapshot_id", "plan_key", "source_sha256",
             "structure_sha256", "rules_version", "asset_version", "language",
             "plan_sha256", "plan_json", "is_current", "created_at"]
    return dict(zip(names, row))


def _get_snapshot(conn: sqlite3.Connection, snapshot_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM source_structure_snapshot WHERE id=?", (snapshot_id,)
    ).fetchone()
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    if isinstance(row, dict):
        return dict(row)
    names = ["id", "chapter_id", "source_path", "source_sha256",
             "structure_sha256", "schema_version", "structure_json",
             "is_current", "created_at"]
    return dict(zip(names, row))


def _latest_snapshot(conn: sqlite3.Connection, chapter_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM source_structure_snapshot WHERE chapter_id=? "
        "ORDER BY is_current DESC, id DESC LIMIT 1",
        (chapter_id,),
    ).fetchone()
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    if isinstance(row, dict):
        return dict(row)
    names = ["id", "chapter_id", "source_path", "source_sha256",
             "structure_sha256", "schema_version", "structure_json",
             "is_current", "created_at"]
    return dict(zip(names, row))


def ensure_current_plan(
    conn: sqlite3.Connection,
    chapter_id: int,
    *,
    snapshot: dict[str, Any] | None = None,
    rules_version: str | None = None,
    language: str = DEFAULT_LANGUAGE,
    asset_version: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any] | None:
    """Return the current plan version for these inputs, building once if needed."""
    ensure_plan_schema(conn)
    rules = rules_version or current_rules_version()
    now = _now_ms() if now_ms is None else int(now_ms)
    started_tx = not conn.in_transaction
    if started_tx:
        conn.execute("BEGIN IMMEDIATE")
    try:
        snap = snapshot or _latest_snapshot(conn, chapter_id)
        if snap is None:
            if started_tx:
                conn.commit()
            return None
        source_sha = str(snap.get("source_sha256") or "")
        structure_sha = str(snap.get("structure_sha256") or "")
        assets = asset_version if asset_version is not None else compute_asset_version(conn, chapter_id)
        key = compute_plan_key(
            chapter_id=chapter_id,
            source_sha256=source_sha,
            structure_sha256=structure_sha,
            rules_version=rules,
            asset_version=assets,
            language=language,
        )
        existing = _find_version(conn, chapter_id, key)
        if existing is not None:
            if int(existing.get("is_current", 0) or 0) != 1:
                conn.execute(
                    "UPDATE lesson_plan_version SET is_current=0 "
                    "WHERE chapter_id=? AND is_current=1",
                    (chapter_id,),
                )
                conn.execute(
                    "UPDATE lesson_plan_version SET is_current=1 WHERE id=?",
                    (int(existing["id"]),),
                )
                existing = _get_version_by_id(conn, int(existing["id"])) or existing
            if started_tx:
                conn.commit()
            return existing
        try:
            structure = json.loads(snap["structure_json"])
        except (TypeError, json.JSONDecodeError):
            if started_tx:
                conn.commit()
            return None
        if structure.get("status") != "ok":
            if started_tx:
                conn.commit()
            return None
        legacy = legacy_bundle_from_db(conn, chapter_id)
        plan = build_default_plan(structure, legacy=legacy)
        check = validate_default_plan(plan, structure)
        if plan.get("status") != "ok" or not check.get("valid"):
            if started_tx:
                conn.commit()
            return None
        plan_json = _canonical(plan)
        plan_sha = _sha256(plan_json)
        conn.execute(
            "UPDATE lesson_plan_version SET is_current=0 "
            "WHERE chapter_id=? AND is_current=1",
            (chapter_id,),
        )
        try:
            conn.execute(
                """INSERT INTO lesson_plan_version(
                    chapter_id, snapshot_id, plan_key, source_sha256, structure_sha256,
                    rules_version, asset_version, language, plan_sha256, plan_json,
                    is_current, created_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,1,?)""",
                (
                    chapter_id, int(snap["id"]), key, source_sha, structure_sha,
                    rules, assets, language, plan_sha, plan_json, now,
                ),
            )
        except sqlite3.IntegrityError:
            # Another writer won a concurrent build: reuse its version.
            existing = _find_version(conn, chapter_id, key)
            if existing is None:
                raise
            if started_tx:
                conn.commit()
            return existing
        version = _find_version(conn, chapter_id, key)
        if started_tx:
            conn.commit()
        return version
    except Exception:
        if started_tx:
            conn.rollback()
        raise


def refresh_snapshot_from_disk(conn: sqlite3.Connection, chapter_id: int) -> bool:
    """If a registered source file changed on disk, register a new snapshot.

    Missing files keep the stored snapshot untouched (degraded old data still
    reads its fixed snapshot); only a changed digest creates a new snapshot.
    """
    ensure_plan_schema(conn)
    snap = _latest_snapshot(conn, chapter_id)
    if snap is None:
        return False
    source_path = str(snap.get("source_path") or "")
    path = ROOT / source_path
    if not source_path or not path.is_file():
        return False
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual == str(snap.get("source_sha256") or ""):
        return False
    structure = read_source_structure(path, root=ROOT)
    if structure.get("status") != "ok":
        return False
    result = register_chapter_plan(conn, chapter_id, structure)
    return bool(result.get("plan_version_id"))


def load_session_plan(conn: sqlite3.Connection, lesson_session_id: int) -> dict[str, Any] | None:
    """Load a session's fixed plan version and its immutable structure snapshot."""
    ensure_plan_schema(conn)
    try:
        row = conn.execute(
            """SELECT lpv.*, sss.structure_json, sss.schema_version,
                      sss.source_path, ls.plan_version_id AS session_plan_version_id
               FROM lesson_session ls
               JOIN lesson_plan_version lpv ON lpv.id = ls.plan_version_id
               JOIN source_structure_snapshot sss ON sss.id = lpv.snapshot_id
               WHERE ls.id=?""",
            (lesson_session_id,),
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    if row is None:
        return None
    if isinstance(row, dict):
        data = dict(row)
    elif isinstance(row, sqlite3.Row):
        data = dict(row)
    else:
        names = ["id", "chapter_id", "snapshot_id", "plan_key", "source_sha256",
                 "structure_sha256", "rules_version", "asset_version", "language",
                 "plan_sha256", "plan_json", "is_current", "created_at",
                 "structure_json", "schema_version", "source_path",
                 "session_plan_version_id"]
        data = dict(zip(names, row))
    try:
        data["plan"] = json.loads(data["plan_json"])
        data["structure"] = json.loads(data["structure_json"])
    except (KeyError, TypeError, json.JSONDecodeError):
        return None
    return data


def session_capability(conn: sqlite3.Connection, lesson_session_id: int) -> dict[str, Any]:
    ensure_plan_schema(conn)
    row = load_session_plan(conn, lesson_session_id)
    if row is None:
        return {
            "mode": "legacy_limited",
            "capability": "limited",
            "reason": "no_versioned_plan",
        }
    return {
        "mode": "versioned",
        "capability": "structured",
        "version_id": int(row["id"]),
        "plan_key": row["plan_key"],
        "rules_version": row["rules_version"],
        "language": row["language"],
        "source_sha256": row["source_sha256"],
        "structure_sha256": row["structure_sha256"],
        "asset_version": row["asset_version"],
    }
