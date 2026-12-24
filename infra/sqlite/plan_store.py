"""Versioned textbook structure snapshots and reusable lesson plans (T43.3).

Additive schema: existing databases are upgraded with CREATE TABLE IF NOT
EXISTS and one nullable lesson_session.plan_version_id column. Old content,
checkpoints, answers and snapshots are never rebuilt.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any

Row = dict[str, Any]


def _row(row: sqlite3.Row | None) -> Row | None:
    return dict(row) if row is not None else None


def _session_has_plan_column(conn: sqlite3.Connection) -> bool:
    try:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(lesson_session)")}
    except sqlite3.DatabaseError:
        return False
    return "plan_version_id" in columns


def ensure_plan_schema(conn: sqlite3.Connection) -> None:
    """Create plan tables and add lesson_session.plan_version_id if missing."""
    was_in_tx = conn.in_transaction
    conn.execute(
        """CREATE TABLE IF NOT EXISTS source_structure_snapshot (
            id               INTEGER PRIMARY KEY,
            chapter_id       INTEGER NOT NULL REFERENCES chapter(id),
            source_path      TEXT NOT NULL,
            source_sha256    TEXT NOT NULL,
            structure_sha256 TEXT NOT NULL,
            schema_version   TEXT NOT NULL,
            structure_json   TEXT NOT NULL,
            is_current       INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
            created_at       INTEGER NOT NULL,
            UNIQUE (chapter_id, source_sha256, structure_sha256, schema_version)
        )"""
    )
    conn.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS ux_source_snapshot_current
           ON source_structure_snapshot(chapter_id) WHERE is_current = 1"""
    )
    conn.execute(
        """CREATE TABLE IF NOT EXISTS lesson_plan_version (
            id               INTEGER PRIMARY KEY,
            chapter_id       INTEGER NOT NULL REFERENCES chapter(id),
            snapshot_id      INTEGER NOT NULL REFERENCES source_structure_snapshot(id),
            plan_key         TEXT NOT NULL,
            source_sha256    TEXT NOT NULL,
            structure_sha256 TEXT NOT NULL,
            rules_version    TEXT NOT NULL,
            asset_version    TEXT NOT NULL,
            language         TEXT NOT NULL,
            plan_sha256      TEXT NOT NULL,
            plan_json        TEXT NOT NULL,
            is_current       INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
            created_at       INTEGER NOT NULL,
            UNIQUE (chapter_id, plan_key)
        )"""
    )
    conn.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS ux_lesson_plan_current
           ON lesson_plan_version(chapter_id) WHERE is_current = 1"""
    )
    if not _session_has_plan_column(conn):
        # SQLite allows a nullable REFERENCES column add without rebuilding rows.
        conn.execute(
            "ALTER TABLE lesson_session ADD COLUMN plan_version_id INTEGER "
            "REFERENCES lesson_plan_version(id)"
        )
    cols = {row[1] for row in conn.execute("PRAGMA table_info(lesson_session)")}
    if "plan_limited" not in cols:
        conn.execute(
            "ALTER TABLE lesson_session ADD COLUMN plan_limited INTEGER NOT NULL DEFAULT 0"
        )
    if not was_in_tx:
        conn.commit()


class SqlitePlanRepo:
    """Read/write shared structure snapshots and plan versions."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def _fetch_dict(self, sql: str, params: tuple[Any, ...]) -> Row | None:
        cursor = self.conn.execute(sql, params)
        row = cursor.fetchone()
        if row is None:
            return None
        if isinstance(row, dict):
            return dict(row)
        if isinstance(row, sqlite3.Row):
            return dict(row)
        names = [desc[0] for desc in cursor.description or []]
        return dict(zip(names, row))

    # ---- structure snapshots -------------------------------------------
    def insert_snapshot(
        self,
        *,
        chapter_id: int,
        source_path: str,
        source_sha256: str,
        structure_sha256: str,
        schema_version: str,
        structure_json: str,
        now_ms: int,
    ) -> Row:
        self.conn.execute(
            "UPDATE source_structure_snapshot SET is_current=0 "
            "WHERE chapter_id=? AND is_current=1",
            (chapter_id,),
        )
        self.conn.execute(
            """INSERT OR IGNORE INTO source_structure_snapshot(
                chapter_id, source_path, source_sha256, structure_sha256,
                schema_version, structure_json, is_current, created_at
            ) VALUES (?,?,?,?,?,?,1,?)""",
            (
                chapter_id, source_path, source_sha256, structure_sha256,
                schema_version, structure_json, now_ms,
            ),
        )
        row = self.conn.execute(
            """SELECT * FROM source_structure_snapshot
               WHERE chapter_id=? AND source_sha256=? AND structure_sha256=?
                 AND schema_version=?""",
            (chapter_id, source_sha256, structure_sha256, schema_version),
        ).fetchone()
        if row is None:
            raise RuntimeError("source snapshot 写入失败")
        snapshot_id = int(row["id"])
        self.conn.execute(
            "UPDATE source_structure_snapshot SET is_current=1 WHERE id=?",
            (snapshot_id,),
        )
        refreshed = self._fetch_dict(
            "SELECT * FROM source_structure_snapshot WHERE id=?", (snapshot_id,)
        )
        if refreshed is None:
            raise RuntimeError("source snapshot 读取失败")
        return refreshed

    def latest_snapshot(self, chapter_id: int) -> Row | None:
        try:
            return self._fetch_dict(
                "SELECT * FROM source_structure_snapshot WHERE chapter_id=? "
                "ORDER BY is_current DESC, id DESC LIMIT 1",
                (chapter_id,),
            )
        except sqlite3.OperationalError:
            return None

    def get_snapshot(self, snapshot_id: int) -> Row | None:
        try:
            return self._fetch_dict(
                "SELECT * FROM source_structure_snapshot WHERE id=?", (snapshot_id,)
            )
        except sqlite3.OperationalError:
            return None

    # ---- plan versions -------------------------------------------------
    def get_version(self, version_id: int) -> Row | None:
        try:
            return self._fetch_dict(
                "SELECT * FROM lesson_plan_version WHERE id=?", (version_id,)
            )
        except sqlite3.OperationalError:
            return None

    def get_version_by_key(self, chapter_id: int, plan_key: str) -> Row | None:
        try:
            return self._fetch_dict(
                "SELECT * FROM lesson_plan_version WHERE chapter_id=? AND plan_key=?",
                (chapter_id, plan_key),
            )
        except sqlite3.OperationalError:
            return None

    def current_version(self, chapter_id: int) -> Row | None:
        try:
            return self._fetch_dict(
                "SELECT * FROM lesson_plan_version WHERE chapter_id=? AND is_current=1 "
                "ORDER BY id DESC LIMIT 1",
                (chapter_id,),
            )
        except sqlite3.OperationalError:
            return None

    def create_version(
        self,
        *,
        chapter_id: int,
        snapshot_id: int,
        plan_key: str,
        source_sha256: str,
        structure_sha256: str,
        rules_version: str,
        asset_version: str,
        language: str,
        plan_sha256: str,
        plan_json: str,
        now_ms: int,
    ) -> Row:
        self.conn.execute(
            "UPDATE lesson_plan_version SET is_current=0 "
            "WHERE chapter_id=? AND is_current=1",
            (chapter_id,),
        )
        self.conn.execute(
            """INSERT INTO lesson_plan_version(
                chapter_id, snapshot_id, plan_key, source_sha256, structure_sha256,
                rules_version, asset_version, language, plan_sha256, plan_json,
                is_current, created_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,1,?)""",
            (
                chapter_id, snapshot_id, plan_key, source_sha256, structure_sha256,
                rules_version, asset_version, language, plan_sha256, plan_json,
                now_ms,
            ),
        )
        row = self._fetch_dict(
            "SELECT * FROM lesson_plan_version WHERE chapter_id=? AND plan_key=?",
            (chapter_id, plan_key),
        )
        if row is None:
            raise RuntimeError("plan version 写入失败")
        return row

    # ---- session binding ----------------------------------------------
    def for_session(self, lesson_session_id: int) -> Row | None:
        if not _session_has_plan_column(self.conn):
            return None
        try:
            return self._fetch_dict(
                """SELECT lpv.*, sss.structure_json, sss.schema_version,
                          sss.source_path, ls.plan_version_id AS session_plan_version_id
                   FROM lesson_session ls
                   JOIN lesson_plan_version lpv ON lpv.id = ls.plan_version_id
                   JOIN source_structure_snapshot sss ON sss.id = lpv.snapshot_id
                   WHERE ls.id=?""",
                (lesson_session_id,),
            )
        except sqlite3.OperationalError:
            return None

    def session_capability(self, lesson_session_id: int) -> Row | None:
        if not _session_has_plan_column(self.conn):
            return {"mode": "legacy_limited", "capability": "limited", "reason": "schema_missing"}
        row = self.for_session(lesson_session_id)
        if row is None:
            return {"mode": "legacy_limited", "capability": "limited", "reason": "no_versioned_plan"}
        try:
            plan = json.loads(row.get("plan_json") or "")
            structure = json.loads(row.get("structure_json") or "")
        except (TypeError, json.JSONDecodeError):
            return {
                "mode": "legacy_limited",
                "capability": "limited",
                "reason": "plan_invalid",
            }
        if not isinstance(plan, dict) or not isinstance(structure, dict) or plan.get("status") != "ok" or structure.get("status") != "ok":
            return {
                "mode": "legacy_limited",
                "capability": "limited",
                "reason": "plan_invalid",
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

    def bind_session(self, lesson_session_id: int, plan_version_id: int | None) -> None:
        if not _session_has_plan_column(self.conn):
            return
        self.conn.execute(
            "UPDATE lesson_session SET plan_version_id=? WHERE id=?",
            (plan_version_id, lesson_session_id),
        )
