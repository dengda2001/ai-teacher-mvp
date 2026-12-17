"""ch23 seed/import：按 db/schema.sql 重建并导入真实章节内容。

用法：
    .venv/bin/python -m app.seed ch23
    .venv/bin/python -m app.seed ch23 --db /tmp/test.sqlite

特点：
- 幂等：内容表按确定性主键 upsert；学生/课次/作答状态不在这里预置。
- 旧 M0 schema 会被识别并重建为新 schema（旧数据不可兼容，直接迁移）。
- answer_spec 用 LLMGrader 可消费的 {type, fields/values} 格式，并带 tolerance。
- grid / rcd 没有 approved practice item，自动设 explanation_only。
- 每个 evidence KP 的 min_evidence/threshold 按可用 gradeable practice 数计算并断言可达。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from app.ch23_source import (
    CHAPTER_CODE,
    CHAPTER_TITLE,
    SUBJECT_CODE,
    SUBJECT_NAME,
    SRC,
    lesson_blocks_json,
    parse_ch23,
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


def _numeric_spec(fields: list[dict[str, Any]]) -> str:
    """生成 LLMGrader 可解析的多字段 numeric answer_spec。"""
    return json.dumps({"type": "numeric", "fields": fields}, ensure_ascii=False)


def _field(
    key: str,
    label: str,
    value: float,
    unit: str,
    tolerance: float,
) -> dict[str, Any]:
    return {
        "key": key,          # 提交 JSON 的字段 key
        "label": label,      # 学生界面显示名
        "value": value,      # 标准答案数值
        "unit": unit,        # 单位
        "tolerance": tolerance,  # 绝对容差
    }


SHORT_TEXT_SPEC = json.dumps({"type": "short_text"}, ensure_ascii=False)

# (anchor, 源题号) -> (answer_type, gradeable, answer_spec)
# answer_type: 0=numeric, 3=short_text（M1a 只支持这两种）。
PRACTICE_SPECS: dict[tuple[str, int], tuple[int, int, str]] = {
    ("heat", 1): (
        0,
        1,
        _numeric_spec(
            [
                _field("R", "Resistance", 4.0, "Ω", 0.05),
                _field("P", "Power", 36.0, "W", 0.5),
                _field("W", "Energy", 8640.0, "J", 50.0),
            ]
        ),
    ),
    ("heat", 2): (3, 1, SHORT_TEXT_SPEC),
    ("filament", 5): (3, 1, SHORT_TEXT_SPEC),
    ("filament", 6): (
        0,
        1,
        _numeric_spec(
            [
                _field("R1", "Resistance at 1.5 V", 50.0, "Ω", 0.5),
                _field("R2", "Resistance at 3.0 V", 66.7, "Ω", 0.5),
            ]
        ),
    ),
    ("home", 11): (
        0,
        1,
        _numeric_spec(
            [
                _field("I_each", "Current in each lamp", 0.20, "A", 0.01),
                _field("I_total", "Initial total current", 1.20, "A", 0.05),
                _field("I_after", "Current after one lamp fails", 1.00, "A", 0.05),
            ]
        ),
    ),
    ("home", 12): (3, 1, SHORT_TEXT_SPEC),
    ("earth", 13): (
        0,
        1,
        _numeric_spec([_field("I_fault", "Fault current", 50.0, "A", 0.5)]),
    ),
    ("earth", 14): (3, 1, SHORT_TEXT_SPEC),
    ("fuse", 15): (
        0,
        1,
        _numeric_spec(
            [
                _field("I", "Normal current", 2.0, "A", 0.05),
                _field("fuse_rating", "Smallest suitable fuse rating", 3.0, "A", 0.01),
            ]
        ),
    ),
    ("fuse", 16): (3, 1, SHORT_TEXT_SPEC),
    ("energy", 19): (
        0,
        1,
        _numeric_spec([_field("W", "Energy", 15480000.0, "J", 500000.0)]),
    ),
    ("energy", 20): (
        0,
        1,
        _numeric_spec(
            [
                _field("time_h", "Total time", 0.9333, "h", 0.01),
                _field("W_kWh", "Energy use", 8.40, "kWh", 0.05),
                _field("cost_eur", "Cost", 2.69, "EUR", 0.02),
            ]
        ),
    ),
    ("water", 21): (
        0,
        1,
        _numeric_spec(
            [
                _field("W", "Electrical energy", 15480000.0, "J", 500000.0),
                _field("delta_T", "Temperature rise", 55.0, "K", 0.5),
                _field("m", "Maximum mass of water", 67.3, "kg", 0.5),
            ]
        ),
    ),
    ("water", 22): (
        0,
        1,
        _numeric_spec(
            [
                _field("W_input", "Electrical input energy", 180000.0, "J", 500.0),
                _field("delta_T", "Temperature rise", 70.0, "K", 0.5),
                _field("E_water", "Useful heat", 146300.0, "J", 500.0),
                _field("efficiency", "Efficiency", 81.3, "%", 0.5),
            ]
        ),
    ),
}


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
        return False

    conn.execute("PRAGMA foreign_keys = OFF")
    for kind, name in conn.execute(
        "SELECT type, name FROM sqlite_master "
        "WHERE type IN ('view','table') AND name NOT LIKE 'sqlite_%'"
    ).fetchall():
        conn.execute(f'DROP {kind.upper()} IF EXISTS "{name}"')
    conn.commit()
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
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


def seed_ch23(db_path: str | Path | None = None) -> dict[str, int]:
    """导入 ch23 全部内容；返回各表行数。"""
    parsed = parse_ch23(SRC)
    blocks_by_anchor = _load_blocks(parsed)
    now = _now_ms()

    db = Path(db_path) if db_path is not None else DEFAULT_DB
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        ensure_schema(conn)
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

        # ---------------- 题目规格计数（先算阈值，再写 KP） ----------------
        practice_counts: dict[str, int] = {}
        for question in parsed["questions"]:
            spec = PRACTICE_SPECS.get((question["anchor"], int(question["number"])))
            if spec and spec[1] == 1:
                practice_counts[question["anchor"]] = practice_counts.get(question["anchor"], 0) + 1

        kp_ids: dict[str, int] = {}
        for ordinal, section in enumerate(parsed["sections"], start=1):
            anchor = section["anchor"]
            teachable = int(section.get("is_teachable", 1))
            required = 1 if teachable else 0
            n = practice_counts.get(anchor, 0)
            if not teachable or n == 0:
                assessment_mode = 1          # explanation_only
                min_evidence = 0
                threshold = 1.0
            else:
                assessment_mode = 0          # evidence
                min_evidence = min(3, n)
                threshold = (1 + min_evidence) / (2 + min_evidence)
                # 可达性断言：至少要有 min_evidence 道可判分题，且阈值不超过满正确时的 level。
                assert min_evidence <= n, (anchor, min_evidence, n)
                assert threshold <= (1 + min_evidence) / (2 + min_evidence) + 1e-9
            kp_ids[anchor] = ordinal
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
        item_rows: list[dict[str, Any]] = []
        for example in parsed["examples"]:
            item_rows.append({
                "kind": "example",
                "anchor": example["anchor"],
                "number": example["number"],
                "title": example["title"],
                "stem": example["question"],
                "answer": example["answer"],
                "steps": example["steps"],
                "purpose": 0,
                "answer_type": 3,
                "gradeable": 1,
                "answer_spec": SHORT_TEXT_SPEC,
                "source_note": "",
            })
        for question in parsed["questions"]:
            anchor = question["anchor"]
            number = int(question["number"])
            spec = PRACTICE_SPECS.get((anchor, number))
            if spec is None:
                raise RuntimeError(f"缺少题目 answer_spec 配置：{anchor}:{number}")
            answer_type, gradeable, answer_spec = spec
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
            })

        for item_id, item in enumerate(item_rows, start=1):
            anchor = item["anchor"]
            kp_id = kp_ids[anchor]
            if item["kind"] == "example":
                code = f"{CHAPTER_CODE}:ex:{anchor}:{item['number']}"
                source_ref = {"source": "data/source/ch23.html", "anchor": anchor,
                              "kind": "worked_example", "number": item["number"]}
            else:
                code = f"{CHAPTER_CODE}:q:{anchor}:{item['number']}"
                source_ref = {"source": "data/source/ch23.html", "anchor": anchor,
                              "kind": "question", "number": item["number"]}
            provenance = {
                "title": item["title"],
                "source": "data/source/ch23.html",
                "anchor": anchor,
                "number": item["number"],
                "item_kind": item["kind"],
            }
            if item.get("source_note"):
                provenance["source_note"] = item["source_note"]
            with conn:
                upsert(conn, "item", {
                    "id": item_id,
                    "code": code,
                    "knowledge_point_id": kp_id,
                    "purpose": item["purpose"],
                    "difficulty": None,
                    "skill_tags": "[]",
                    "misconception": None,
                    "status": 0,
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
                    "status": 4,           # approved
                    "is_current": 1,
                    "supersedes_version_id": None,
                    "reviewed_by": ADMIN_ID,
                    "reviewed_at": now,
                    "review_note": "seeded from ch23 source",
                    "created_at": now,
                })

        # ---------------- 图示 ----------------
        for visual in parsed["visuals"]:
            anchor = visual["anchor"]
            kp_id = kp_ids[anchor]
            asset = ROOT / visual["path"]
            if not asset.exists():
                raise RuntimeError(f"visual 资产不存在：{asset}")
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
    args = parser.parse_args(argv)
    if args.chapter not in ("ch23", CHAPTER_CODE):
        print(f"unsupported chapter: {args.chapter}", file=sys.stderr)
        return 2
    counts = seed_ch23(args.db)
    print("seeded ch23 ->", args.db)
    for table, count in counts.items():
        print(f"  {table:16s} {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
