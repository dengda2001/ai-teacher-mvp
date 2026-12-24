"""ch23 seed/import：按 db/schema.sql 重建并导入真实章节内容。

用法：
    .venv/bin/python -m app.seed ch23
    .venv/bin/python -m app.seed ch23 --db /tmp/test.sqlite

特点：
- 幂等：内容表按确定性主键 upsert；学生/课次/作答状态不在这里预置。
- 旧 M0 schema 会被识别并重建为新 schema（旧数据不可兼容，直接迁移）。
- answer_spec 用 LLMGrader 可消费的 {type, fields/values} 格式，并带 tolerance。
- 没有自动通过或教师批准的可判分练习的 KP（如 grid / rcd，以及例外待审时的 energy / water）设为 explanation_only。
- 每个 evidence KP 的 min_evidence/threshold 按自动通过/教师批准的可判分 practice 数计算并断言可达。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from infra.item_rules import rules

from app.ch23_source import (
    CHAPTER_CODE,
    CHAPTER_TITLE,
    SUBJECT_CODE,
    SUBJECT_NAME,
    SRC,
    lesson_blocks_json,
    parse_ch23,
)
from app.course_coverage import coverage_report, part_keys, source_inventory
from app.plan_store import register_chapter_plan
from app.source_units import read_source_structure
from infra.sqlite.plan_store import ensure_plan_schema
from app.import_review import (
    AUTO_APPROVED,
    evaluate_item,
    report_for_db,
    review_note,
    write_report,
)

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "db" / "schema.sql"
LESSON_STRUCT_PATH = ROOT / "data" / "lesson_struct.json"
DEFAULT_DB = ROOT / "data" / "ch23.sqlite"

TENANT_ID = 1
ADMIN_ID = 1
STUDENT_ID = 2
SUBJECT_ID = 1
CHAPTER_ID = 1

KIND_MAP = {
    "eyebrow": 0,
    "heading": 1,
    "p": 2,
    "paragraph": 2,
    "note": 3,
    "list": 4,
    "equation": 6,
    "table": 7,
}


SHORT_TEXT_SPEC = json.dumps({"type": "short_text"}, ensure_ascii=False)


def _chapter_rules(chapter_code: str) -> dict:
    result = {}
    for key, rule in rules("practice").items():
        chapter, anchor, number = key.rsplit(":", 2)
        if chapter == chapter_code:
            result[(anchor, int(number))] = rule
    return result


PRACTICE_RULES = _chapter_rules(CHAPTER_CODE)
PRACTICE_SPECS = {
    key: (
        rule["answer_type"], rule["gradeable"],
        json.dumps(rule["answer_spec"], ensure_ascii=False),
    )
    for key, rule in PRACTICE_RULES.items()
}


def _source_sha256() -> str:
    return hashlib.sha256(SRC.read_bytes()).hexdigest()


def kp_modes(teachable: int, approved_practices: int) -> tuple[int, int, float]:
    if not teachable or approved_practices == 0:
        return 1, 0, 1.0  # explanation_only
    min_evidence = min(3, approved_practices)
    assert min_evidence <= approved_practices
    threshold = (1 + min_evidence) / (2 + min_evidence)
    assert threshold <= (1 + min_evidence) / (2 + min_evidence) + 1e-9
    return 0, min_evidence, threshold


_kp_modes = kp_modes


def _now_ms() -> int:
    return int(time.time() * 1000)


def _schema_tables(conn: sqlite3.Connection) -> set[str]:
    return {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }


SCHEMA_VERSION = 2


def ensure_regrade_schema(conn: sqlite3.Connection) -> None:
    """Additive v2 migration. Do not trigger the destructive legacy rebuild."""
    conn.execute("""CREATE TABLE IF NOT EXISTS answer_regrade (
  submission_id TEXT PRIMARY KEY REFERENCES answer(submission_id),
  original_verdict INTEGER NOT NULL CHECK (original_verdict IN (2,4)),
  started_at INTEGER NOT NULL,
  finished_at INTEGER,
  feedback TEXT
);""")


def ensure_review_schema(conn: sqlite3.Connection) -> None:
    """Additive v2 migration: teacher review history table. Never rebuilds answers."""
    conn.execute("""CREATE TABLE IF NOT EXISTS content_review (
  id              INTEGER PRIMARY KEY,
  tenant_id       INTEGER NOT NULL REFERENCES tenant(id),
  item_version_id INTEGER NOT NULL REFERENCES item_version(id),
  reviewer_id     INTEGER NOT NULL REFERENCES app_user(id),
  action          TEXT NOT NULL CHECK (action IN ('approve', 'changes_requested', 'pending_review')),
  prev_status     INTEGER NOT NULL CHECK (prev_status IN (0, 1, 2, 3, 4, 5, 6)),
  new_status      INTEGER NOT NULL CHECK (new_status IN (0, 1, 2, 3, 4, 5, 6)),
  prev_is_current INTEGER NOT NULL CHECK (prev_is_current IN (0, 1)),
  new_is_current  INTEGER NOT NULL CHECK (new_is_current IN (0, 1)),
  prev_decision   TEXT,
  new_decision    TEXT,
  note            TEXT,
  request_id      TEXT,
  created_at      INTEGER NOT NULL,
  UNIQUE (tenant_id, request_id)
);""")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS ix_content_review_item "
        "ON content_review(tenant_id, item_version_id, id)"
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_content_review_no_update
           BEFORE UPDATE ON content_review
           BEGIN SELECT RAISE(ABORT, 'content_review is append-only'); END"""
    )
    conn.execute(
        """CREATE TRIGGER IF NOT EXISTS trg_content_review_no_delete
           BEFORE DELETE ON content_review
           BEGIN SELECT RAISE(ABORT, 'content_review is append-only'); END"""
    )


def ensure_schema(conn: sqlite3.Connection) -> bool:
    """确保数据库符合 db/schema.sql；旧 M0/旧版本 schema 会重建。返回是否重建。"""
    tables = _schema_tables(conn)
    required = {
        "tenant", "app_user", "subject", "chapter", "knowledge_point",
        "equation", "lesson_block", "visual", "item", "item_version",
        "lesson_product", "lesson_session", "credit_txn", "kp_progress",
        "answer", "event", "student_memory",
        "turn_idempotency", "turn_log",
    }
    version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if required.issubset(tables) and version >= SCHEMA_VERSION:
        ensure_regrade_schema(conn)
        ensure_review_schema(conn)
        return False

    conn.execute("PRAGMA foreign_keys = OFF")
    for kind, name in conn.execute(
        "SELECT type, name FROM sqlite_master "
        "WHERE type IN ('view','table') AND name NOT LIKE 'sqlite_%'"
    ).fetchall():
        conn.execute(f'DROP {kind.upper()} IF EXISTS "{name}"')
    conn.commit()
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    ensure_review_schema(conn)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.commit()
    return True


def upsert(conn: sqlite3.Connection, table: str, data: dict[str, Any]) -> None:
    """按主键 id upsert 一行；列名全部来自本文件内固定常量。"""
    columns = list(data.keys())
    placeholders = ",".join("?" for _ in columns)
    update_cols = [col for col in columns if col != "id"]
    assignments = ", ".join(f"{col}=excluded.{col}" for col in update_cols)
    sql = (
        f"INSERT INTO {table}({','.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT(id) DO UPDATE SET {assignments}"
    )
    conn.execute(sql, [data[col] for col in columns])


def _load_blocks(parsed: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """优先读 extract 脚本产出的 lesson_struct.json；缺失时回退到源解析结果。"""
    if LESSON_STRUCT_PATH.exists():
        data = json.loads(LESSON_STRUCT_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return lesson_blocks_json(parsed)


def _build_block_rows(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """把一个 KP 的 JSON blocks 转成 lesson_block 行（equation 行由 seed 阶段创建）。"""
    block_rows: list[dict[str, Any]] = []
    for ordinal, block in enumerate(blocks, start=1):
        block_type = str(block.get("type") or "p")
        kind = KIND_MAP.get(block_type, 2)
        payload: dict[str, Any] | None = None
        if block_type == "list":
            kind = 5 if block.get("ordered") else 4
            items = [str(item) for item in block.get("items", [])]
            text = "\n".join(items)
            payload = {"ordered": bool(block.get("ordered")), "items": items}
        elif block_type == "table":
            caption = str(block.get("caption") or "")
            headers = [str(item) for item in block.get("headers", [])]
            rows = [[str(cell) for cell in row] for row in block.get("rows", [])]
            lines = ([caption] if caption else []) + [" | ".join(headers)]
            lines.extend(" | ".join(row) for row in rows)
            text = "\n".join(line for line in lines if line)
            payload = {"caption": caption, "headers": headers, "rows": rows}
        elif block_type == "equation":
            title = str(block.get("title") or "")
            items = [str(item) for item in block.get("items", [])]
            text = "\n".join(([title] if title else []) + items)
            payload = {"title": title, "items": items}
        else:
            text = str(block.get("text") or "")
        block_rows.append(
            {
                "ordinal": ordinal,
                "code_suffix": f"b{ordinal}",
                "kind": kind,
                "text": text,
                "tex": None,
                "payload": json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                "equation_data": (block_type, block),
            }
        )
    return block_rows


def retire_legacy_drawing(db_path: str | Path) -> None:
    """Remove the original Q5 from new selections without rewriting any answer/version."""
    with closing(sqlite3.connect(str(db_path))) as conn, conn:
        row = conn.execute(
            """UPDATE item SET status=1, updated_at=?
               WHERE code=? AND status=0 AND EXISTS (
                 SELECT 1 FROM item_version v WHERE v.item_id=item.id
                 AND v.version=1 AND v.answer_type=3
               ) RETURNING knowledge_point_id""",
            (_now_ms(), f"{CHAPTER_CODE}:q:filament:5"),
        ).fetchone()
        if row:
            conn.execute(
                """UPDATE knowledge_point SET min_evidence=1, threshold=?
                   WHERE id=? AND anchor='filament' AND min_evidence=2
                   AND (SELECT count(*) FROM item i JOIN item_version v ON v.item_id=i.id
                        WHERE i.knowledge_point_id=? AND i.purpose=1 AND i.status=0
                        AND v.is_current=1 AND v.status=4)=1""",
                (2 / 3, row[0], row[0]),
            )


def recompute_ch23_kp_modes(conn: sqlite3.Connection, now_ms: int) -> None:
    """Derive ch23 KP modes from auto/teacher-approved current practices."""
    chapter = conn.execute("SELECT id FROM chapter WHERE code=?", (CHAPTER_CODE,)).fetchone()
    if chapter is None:
        return
    rows = conn.execute(
        "SELECT id, is_teachable FROM knowledge_point WHERE chapter_id=? ORDER BY ordinal",
        (chapter[0],),
    ).fetchall()
    for row in rows:
        n = 0
        if int(row["is_teachable"]):
            n = int(conn.execute(
                """SELECT count(*) FROM item i JOIN item_version v ON v.item_id=i.id
                   WHERE i.knowledge_point_id=? AND i.purpose=1 AND i.status=0
                   AND v.is_current=1 AND v.status=4 AND v.gradeable=1""",
                (row["id"],),
            ).fetchone()[0])
        mode, min_evidence, threshold = _kp_modes(int(row["is_teachable"]), n)
        conn.execute(
            "UPDATE knowledge_point SET assessment_mode=?, min_evidence=?, threshold=?, "
            "updated_at=? WHERE id=?",
            (mode, min_evidence, threshold, now_ms, row["id"]),
        )


def _parse_json(value: Any, default: Any) -> Any:
    if isinstance(value, str) and value.strip():
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return default
    return value if value is not None else default


def _item_location(code: str, provenance: Any) -> tuple[str | None, int | None]:
    data = _parse_json(provenance, {})
    anchor = data.get("anchor") if isinstance(data, dict) else None
    number = data.get("number") if isinstance(data, dict) else None
    if anchor and number is not None:
        try:
            return str(anchor), int(number)
        except (TypeError, ValueError):
            pass
    parts = code.split(":")
    if len(parts) >= 2:
        try:
            return parts[-2], int(parts[-1])
        except ValueError:
            pass
    return None, None


def migrate_legacy_review(db_path: str | Path) -> int:
    """Safely add review states to legacy seeded rows without touching answers/progress.

    Only rows lacking provenance.review are evaluated; teacher decisions and already
    migrated rows are left untouched. Returns the number of migrated versions.
    """
    with closing(sqlite3.connect(str(db_path))) as conn:
        conn.row_factory = sqlite3.Row
        with conn:
            rows = conn.execute(
                """SELECT i.code AS code, i.purpose AS purpose, iv.id AS id,
                          iv.stem AS stem, iv.answer AS answer, iv.answer_type AS answer_type,
                          iv.gradeable AS gradeable, iv.answer_spec AS answer_spec,
                          iv.media AS media, iv.source_refs AS source_refs,
                          iv.provenance AS provenance
                   FROM item i JOIN item_version iv ON iv.item_id=i.id
                   WHERE i.code LIKE ? ORDER BY i.id""",
                (f"{CHAPTER_CODE}:%",),
            ).fetchall()
            now = _now_ms()
            source_sha = _source_sha256()
            changed = 0
            for row in rows:
                provenance = _parse_json(row["provenance"], {})
                if not isinstance(provenance, dict):
                    provenance = {}
                if isinstance(provenance.get("review"), dict):
                    continue
                code = row["code"]
                anchor, number = _item_location(code, provenance)
                rule = PRACTICE_RULES.get((anchor, number)) if int(row["purpose"]) == 1 else None
                decision = evaluate_item(
                    code=code,
                    purpose=int(row["purpose"]),
                    stem=row["stem"],
                    answer=row["answer"],
                    answer_type=int(row["answer_type"]),
                    gradeable=int(row["gradeable"]),
                    answer_spec=row["answer_spec"],
                    media=_parse_json(row["media"], []),
                    source_answer=row["answer"] if int(row["purpose"]) == 1 else None,
                    source_sha256=source_sha,
                    declared_review_flags=(rule or {}).get("review_flags") or [],
                    source_refs=_parse_json(row["source_refs"], []),
                )
                approved = decision["decision"] == AUTO_APPROVED
                provenance["review"] = decision
                conn.execute(
                    "UPDATE item_version SET status=?, is_current=?, reviewed_by=?, "
                    "reviewed_at=?, review_note=?, provenance=? WHERE id=?",
                    (
                        4 if approved else 3,
                        1 if approved else 0,
                        None,
                        now,
                        review_note(decision),
                        json.dumps(provenance, ensure_ascii=False),
                        row["id"],
                    ),
                )
                changed += 1
            if changed:
                recompute_ch23_kp_modes(conn, now)
            return changed


def seed_inventory(parsed, sha):
    chapter = parsed["chapter"]
    code = chapter["code"]
    points = {f"{code}#{s['anchor']}": s["anchor"] for s in parsed["sections"]}
    questions = []
    for purpose, kind, group in ((0, "ex", "examples"), (1, "q", "questions")):
        for q in parsed[group]:
            anchor, number = q["anchor"], q["number"]
            spec = PRACTICE_RULES.get((anchor, number), {}).get("answer_spec", {}) if purpose else {}
            questions.append(dict(target=f"{code}#{anchor}", code=f"{code}:{kind}:{anchor}:{number}",
                                  purpose=purpose, locator=f"{anchor}:{kind}:{number}", parts=part_keys(spec)))
    visuals = [dict(knowledge_point_id=f"{code}#{v['anchor']}", id=f"{v['anchor']}:figure:{v['ordinal']}",
                    path=v["path"]) for v in parsed["visuals"]]
    return source_inventory(chapter, sha, points, questions, visuals)


def seed_ch23(
    db_path: str | Path | None = None,
    *,
    report_path: str | Path | None = None,
    register_plan: bool = True,
) -> dict[str, int]:
    """导入 ch23 全部内容；返回各表行数。可选写出自动通过/待审例外报告。"""
    parsed = parse_ch23(SRC)
    blocks_by_anchor = _load_blocks(parsed)
    now = _now_ms()

    db = Path(db_path) if db_path is not None else DEFAULT_DB
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        ensure_schema(conn)
        ensure_plan_schema(conn)
        conn.execute("PRAGMA foreign_keys = ON")

        # ---------------- 身份 / 课程 ----------------
        with conn:
            upsert(conn, "tenant", {
                "id": TENANT_ID, "code": "demo", "name": "Demo School",
                "status": 0, "created_at": now, "updated_at": now,
            })
            upsert(conn, "app_user", {
                "id": ADMIN_ID, "tenant_id": TENANT_ID, "email": "admin@example.com",
                "display_name": "Admin", "role": 1, "status": 0,
                "created_at": now, "updated_at": now,
            })
            upsert(conn, "app_user", {
                "id": STUDENT_ID, "tenant_id": TENANT_ID,
                "email": "student@example.com", "display_name": "Demo Student",
                "role": 0, "status": 0, "created_at": now, "updated_at": now,
            })
            upsert(conn, "subject", {
                "id": SUBJECT_ID, "code": SUBJECT_CODE, "name": SUBJECT_NAME,
                "status": 0, "created_at": now, "updated_at": now,
            })
            upsert(conn, "chapter", {
                "id": CHAPTER_ID, "subject_id": SUBJECT_ID, "code": CHAPTER_CODE,
                "title": CHAPTER_TITLE, "rel_path": "data/source/ch23.html",
                "ordinal": 23, "status": 1, "created_at": now, "updated_at": now,
            })
            upsert(conn, "lesson_product", {
                "id": 1, "code": "single_40min", "kind": 1, "duration_s": 2400,
                "max_chapters": 1, "credit_cost": 1, "price_cents": 499,
                "currency": "EUR", "status": 0, "created_at": now, "updated_at": now,
            })
            upsert(conn, "lesson_product", {
                "id": 2, "code": "trial_40min", "kind": 0, "duration_s": 2400,
                "max_chapters": 1, "credit_cost": 1, "price_cents": 0,
                "currency": "EUR", "status": 0, "created_at": now, "updated_at": now,
            })

        # ---------------- 题库评估：自动通过 / 待审例外 ----------------
        source_sha = _source_sha256()
        kp_ids = {
            section["anchor"]: ordinal
            for ordinal, section in enumerate(parsed["sections"], start=1)
        }
        item_rows: list[dict[str, Any]] = []
        for example in parsed["examples"]:
            anchor = example["anchor"]
            number = example["number"]
            code = f"{CHAPTER_CODE}:ex:{anchor}:{number}"
            source_ref = {"source": "data/source/ch23.html", "anchor": anchor,
                          "kind": "worked_example", "number": number}
            decision = evaluate_item(
                code=code, purpose=0, stem=example["question"], answer=example["answer"],
                answer_type=3, gradeable=1, answer_spec=SHORT_TEXT_SPEC, media=[],
                source_answer=None, source_sha256=source_sha, source_refs=[source_ref],
            )
            item_rows.append({
                "kind": "example",
                "anchor": anchor,
                "number": number,
                "title": example["title"],
                "stem": example["question"],
                "answer": example["answer"],
                "steps": example["steps"],
                "purpose": 0,
                "answer_type": 3,
                "gradeable": 1,
                "answer_spec": SHORT_TEXT_SPEC,
                "source_note": "",
                "code": code,
                "source_ref": source_ref,
                "decision": decision,
            })
        for question in parsed["questions"]:
            anchor = question["anchor"]
            number = int(question["number"])
            spec = PRACTICE_SPECS.get((anchor, number))
            rule = PRACTICE_RULES.get((anchor, number))
            if spec is None or rule is None:
                raise RuntimeError(f"缺少题目 answer_spec 配置：{anchor}:{number}")
            answer_type, gradeable, answer_spec = spec
            code = f"{CHAPTER_CODE}:q:{anchor}:{number}"
            source_ref = {"source": "data/source/ch23.html", "anchor": anchor,
                          "kind": "question", "number": number}
            decision = evaluate_item(
                code=code, purpose=1, stem=question["question"], answer=question["answer"],
                answer_type=answer_type, gradeable=gradeable, answer_spec=answer_spec,
                media=[], source_answer=question["answer"], source_sha256=source_sha,
                declared_review_flags=rule.get("review_flags") or [],
                source_refs=[source_ref],
            )
            item_rows.append({
                "kind": "question",
                "anchor": anchor,
                "number": number,
                "title": question["title"],
                "stem": question["question"],
                "answer": question["answer"],
                "steps": question["steps"],
                "purpose": 1,
                "answer_type": answer_type,
                "gradeable": gradeable,
                "answer_spec": answer_spec,
                "source_note": question.get("source_note") or "",
                "code": code,
                "source_ref": source_ref,
                "decision": decision,
            })

        # ---------------- 审核状态：自动结果或保留同内容的教师决定 ----------------
        for item_id, item in enumerate(item_rows, start=1):
            decision = item["decision"]
            approved = decision["decision"] == AUTO_APPROVED
            version_status = 4 if approved else 3          # approved / pending_review
            is_current = 1 if approved else 0
            reviewed_by: int | None = None
            reviewed_at = now
            note = review_note(decision)
            review = decision
            existing = conn.execute(
                "SELECT status, is_current, reviewed_by, reviewed_at, review_note, provenance "
                "FROM item_version WHERE id=?",
                (item_id,),
            ).fetchone()
            if existing is not None:
                old_provenance = _parse_json(existing["provenance"], {})
                old_review = old_provenance.get("review") if isinstance(old_provenance, dict) else None
                if (
                    isinstance(old_review, dict)
                    and old_review.get("decided_by") == "teacher"
                    and old_review.get("checksum") == decision["checksum"]
                ):
                    version_status = int(existing["status"])
                    is_current = int(existing["is_current"])
                    reviewed_by = existing["reviewed_by"]
                    reviewed_at = existing["reviewed_at"]
                    note = existing["review_note"]
                    review = old_review
            item["resolved"] = {
                "status": version_status,
                "is_current": is_current,
                "reviewed_by": reviewed_by,
                "reviewed_at": reviewed_at,
                "review_note": note,
                "review": review,
            }

        # ---------------- 阈值：仅计自动通过/教师批准的可判分练习 ----------------
        practice_counts: dict[str, int] = {}
        for item in item_rows:
            resolved = item["resolved"]
            if (
                item["purpose"] == 1
                and int(item["gradeable"]) == 1
                and resolved["status"] == 4
                and resolved["is_current"] == 1
            ):
                anchor = item["anchor"]
                practice_counts[anchor] = practice_counts.get(anchor, 0) + 1

        for ordinal, section in enumerate(parsed["sections"], start=1):
            anchor = section["anchor"]
            teachable = int(section.get("is_teachable", 1))
            required = 1 if teachable else 0
            n = practice_counts.get(anchor, 0)
            assessment_mode, min_evidence, threshold = _kp_modes(teachable, n)
            assert min_evidence <= n, (anchor, min_evidence, n)
            with conn:
                upsert(conn, "knowledge_point", {
                    "id": ordinal,
                    "chapter_id": CHAPTER_ID,
                    "code": f"{CHAPTER_CODE}#{anchor}",
                    "anchor": anchor,
                    "title": section["title"],
                    "ordinal": ordinal,
                    "is_teachable": teachable,
                    "is_required": required,
                    "threshold": threshold,
                    "min_evidence": min_evidence,
                    "assessment_mode": assessment_mode,
                    "created_at": now,
                    "updated_at": now,
                })

        # ---------------- 题库：先 item，再 item_version ----------------
        for item_id, item in enumerate(item_rows, start=1):
            anchor = item["anchor"]
            kp_id = kp_ids[anchor]
            code = item["code"]
            source_ref = item["source_ref"]
            resolved = item["resolved"]
            provenance = {
                "title": item["title"],
                "source": "data/source/ch23.html",
                "anchor": anchor,
                "number": item["number"],
                "item_kind": item["kind"],
            }
            if item.get("source_note"):
                provenance["source_note"] = item["source_note"]
            provenance["review"] = resolved["review"]
            with conn:
                upsert(conn, "item", {
                    "id": item_id,
                    "code": code,
                    "knowledge_point_id": kp_id,
                    "purpose": item["purpose"],
                    "difficulty": None,
                    "skill_tags": "[]",
                    "misconception": None,
                    "status": int(item["gradeable"] == 0),
                    "created_at": now,
                    "updated_at": now,
                })
                upsert(conn, "item_version", {
                    "id": item_id,
                    "item_id": item_id,
                    "version": 1,
                    "stem": item["stem"],
                    "stem_tex": None,
                    "answer_type": item["answer_type"],
                    "gradeable": item["gradeable"],
                    "answer": item["answer"],
                    "answer_tex": None,
                    "answer_spec": item["answer_spec"],
                    "answer_spec_version": 1,
                    "solution_steps": json.dumps(item["steps"], ensure_ascii=False),
                    "explanation": None,
                    "media": "[]",
                    "source_refs": json.dumps([source_ref], ensure_ascii=False),
                    "provenance": json.dumps(provenance, ensure_ascii=False),
                    "self_check": None,
                    "status": resolved["status"],
                    "is_current": resolved["is_current"],
                    "supersedes_version_id": None,
                    "reviewed_by": resolved["reviewed_by"],
                    "reviewed_at": resolved["reviewed_at"],
                    "review_note": resolved["review_note"],
                    "created_at": now,
                })

        # ---------------- 图示 ----------------
        for visual in parsed["visuals"]:
            anchor = visual["anchor"]
            kp_id = kp_ids[anchor]
            asset = ROOT / visual["path"]
            if not asset.exists():
                raise RuntimeError(f"visual 资产不存在：{anchor}:figure:{visual['ordinal']} {asset}")
            with conn:
                upsert(conn, "visual", {
                    "id": int(visual["index"]),
                    "chapter_id": CHAPTER_ID,
                    "knowledge_point_id": kp_id,
                    "code": f"{CHAPTER_CODE}:v{visual['index']}",
                    "ordinal": int(visual["ordinal"]),
                    "kind": int(visual["kind"]),
                    "renderer": visual["renderer"],
                    "description": visual["description"],
                    "path": visual["path"],
                    "created_at": now,
                    "updated_at": now,
                })

        # ---------------- 讲义 blocks + equation ----------------
        block_id = 0
        equation_id = 0
        for section in parsed["sections"]:
            anchor = section["anchor"]
            kp_id = kp_ids[anchor]
            blocks = blocks_by_anchor.get(anchor)
            if not blocks:
                raise RuntimeError(f"lesson_struct 缺少 anchor={anchor} 的 blocks")
            block_rows = _build_block_rows(blocks)
            equation_ordinal = 0
            for row in block_rows:
                block_id += 1
                block_type, raw_block = row.pop("equation_data")
                linked_equation_id = None
                if block_type == "equation":
                    equation_id += 1
                    equation_ordinal += 1
                    title = str(raw_block.get("title") or "")
                    items = [str(item) for item in raw_block.get("items", [])]
                    body = "\n".join(items)
                    with conn:
                        upsert(conn, "equation", {
                            "id": equation_id,
                            "knowledge_point_id": kp_id,
                            "code": f"{CHAPTER_CODE}:{anchor}:e{equation_ordinal}",
                            "ordinal": equation_ordinal,
                            "format": 0,       # plain
                            "body": body,
                            "asset_path": None,
                            "plain": body,
                            "alt_text": title or None,
                            "created_at": now,
                            "updated_at": now,
                        })
                    linked_equation_id = equation_id
                with conn:
                    upsert(conn, "lesson_block", {
                        "id": block_id,
                        "knowledge_point_id": kp_id,
                        "code": f"{CHAPTER_CODE}:{anchor}:{row['code_suffix']}",
                        "ordinal": row["ordinal"],
                        "kind": row["kind"],
                        "text": row["text"],
                        "tex": row["tex"],
                        "payload": row["payload"],
                        "equation_id": linked_equation_id,
                        "created_at": now,
                        "updated_at": now,
                    })

        if register_plan:
            try:
                structure = read_source_structure(SRC, root=ROOT)
                register_chapter_plan(conn, CHAPTER_ID, structure)
            except Exception:
                # Missing/changed source degrades to legacy limited reading; it
                # must never break the legacy seed path or student data.
                pass
        if report_path is not None:
            write_report(conn, report_path, CHAPTER_CODE,
                         coverage=coverage_report(conn, seed_inventory(parsed, source_sha)))

        # 统计返回
        tables = [
            "tenant", "app_user", "subject", "chapter", "knowledge_point",
            "equation", "lesson_block", "visual", "item", "item_version",
            "lesson_product",
        ]
        return {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in tables
        }
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed/import chapter content")
    parser.add_argument("chapter", nargs="?", default="ch23", help="chapter code/name（目前只支持 ch23）")
    parser.add_argument("--db", default=str(DEFAULT_DB), help="SQLite 数据库路径")
    parser.add_argument("--report", default=None, help="写出自动通过/待审例外报告 JSON 路径")
    args = parser.parse_args(argv)
    if args.chapter not in ("ch23", CHAPTER_CODE):
        print(f"unsupported chapter: {args.chapter}", file=sys.stderr)
        return 2
    counts = seed_ch23(args.db, report_path=args.report)
    print("seeded ch23 ->", args.db)
    for table, count in counts.items():
        print(f"  {table:16s} {count}")
    report = report_for_db(args.db, CHAPTER_CODE)
    counts_summary = report["counts"]
    print(
        f"review: auto_approved={counts_summary['auto_approved']} "
        f"teacher_approved={counts_summary.get('teacher_approved', 0)} "
        f"pending_review={counts_summary['pending_review']} "
        f"rejected={counts_summary.get('rejected', 0)} "
        f"retired={counts_summary['retired']}"
    )
    for entry in report["pending_review"]:
        rules_text = ", ".join(sorted({
            exception.get("rule", "?") for exception in entry.get("exceptions", [])
        }))
        print(f"  pending {entry['code']}: {rules_text}")
    for advisory in report["advisories"]:
        print(f"  advisory {advisory['code']}: {advisory['rule']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
