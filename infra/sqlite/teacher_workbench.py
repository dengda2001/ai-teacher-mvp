"""Read-only SQLite projections for the teacher workbench.

All reads run inside one read-only connection/snapshot after validating that the
configured teacher is an active admin in an active tenant. Content tables are
global; review history and student counts are tenant-scoped.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import xml.etree.ElementTree as ET
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from infra.item_rules import supplement_legacy_item

ROOT = Path(__file__).resolve().parents[2]
RULE_SET = "import-review-v1"
MAX_SOURCE_BYTES = 5 * 1024 * 1024

BLOCK_KIND_NAMES = {
    0: "eyebrow",
    1: "heading",
    2: "paragraph",
    3: "note",
    4: "list_unordered",
    5: "list_ordered",
    6: "equation",
    7: "table",
}
EQUATION_FORMAT_NAMES = {0: "plain", 1: "latex", 2: "mathml", 3: "image", 4: "html"}
VISUAL_KIND_NAMES = {0: "svg", 1: "html", 2: "canvas", 3: "video"}
ANSWER_TYPE_NAMES = {0: "numeric", 1: "symbolic", 2: "mc", 3: "short_text", 4: "multi_part"}
VERSION_STATUS_LABELS = {
    0: "草稿",
    1: "已验证",
    2: "已评估",
    3: "待审",
    4: "已通过",
    5: "已驳回",
    6: "已替代",
}
DECISION_LABELS = {
    "auto_approved": "规则自动通过",
    "pending_review": "规则待审例外",
    "teacher_approved": "教师已通过",
    "teacher_changes_requested": "教师需修改",
    "teacher_pending_review": "教师转待审",
    "teacher_rejected": "教师已驳回",
}
ACTION_LABELS = {
    "approve": "通过",
    "changes_requested": "需修改",
    "pending_review": "转待审",
}
REVIEW_STATUS_LABELS = {
    "approved": "已通过",
    "pending_review": "待审",
    "changes_requested": "需修改",
    "rejected": "已驳回",
    "superseded": "已替代",
    "draft": "草稿",
    "validated": "已验证",
    "evaluated": "已评估",
}


class SourceUnavailable(Exception):
    """The chapter's original textbook file is missing or unsafe to serve."""


def _json_loads(value: Any, default: Any) -> Any:
    if isinstance(value, str) and value.strip():
        try:
            return json.loads(value)
        except (json.JSONDecodeError, TypeError, RecursionError):
            return default
    return default if value is None else value


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _visual_url(path: Any) -> str:
    value = _text(path)
    if value.startswith(("http://", "https://", "/")):
        return value
    return f"/{value.lstrip('/')}"


def _review_status(status: int, item_status: int, decision: Any) -> str:
    if status == 4:
        return "approved"
    if status == 5:
        return "rejected"
    if status == 6:
        return "superseded"
    if status == 3:
        if decision == "teacher_changes_requested":
            return "changes_requested"
        return "pending_review"
    return {0: "draft", 1: "validated", 2: "evaluated"}.get(status, "unknown")


def _parse_provenance(value: Any) -> dict[str, Any]:
    data = _json_loads(value, {})
    return data if isinstance(data, dict) else {}


def _review_block(provenance: dict[str, Any], *, status: int, is_current: int,
                  item_status: int) -> dict[str, Any]:
    review = provenance.get("review")
    if not isinstance(review, dict):
        review = {}
    decision = review.get("decision")
    exceptions = review.get("exceptions")
    if not isinstance(exceptions, list):
        exceptions = []
    if not review and status == 3:
        exceptions = [{"rule": "review_missing", "detail": "legacy row without provenance.review"}]
    advisories = review.get("advisories") if isinstance(review.get("advisories"), list) else []
    rules_passed = review.get("rules_passed") if isinstance(review.get("rules_passed"), list) else []
    checks = review.get("checks") if isinstance(review.get("checks"), dict) else {}
    review_status = _review_status(status, item_status, decision)
    return {
        "status": status,
        "status_label": VERSION_STATUS_LABELS.get(status, str(status)),
        "is_current": bool(is_current),
        "item_status": item_status,
        "retired": item_status == 1,
        "review_status": review_status,
        "review_status_label": REVIEW_STATUS_LABELS.get(review_status, review_status),
        "decision": decision,
        "decision_label": DECISION_LABELS.get(decision, decision or "未审核"),
        "decided_by": review.get("decided_by"),
        "rule_set": review.get("rule_set"),
        "checks": checks,
        "rules_passed": rules_passed,
        "exceptions": exceptions,
        "advisories": advisories,
        "checksum": review.get("checksum"),
        "source_sha256": review.get("source_sha256"),
        "auto_decision": review.get("auto_decision"),
        "auto_decided_by": review.get("auto_decided_by"),
        "teacher_action": review.get("teacher_action"),
    }


def _item_number(provenance: dict[str, Any], source_refs: list[Any], code: str) -> int | None:
    for candidate in (provenance.get("number"),):
        if isinstance(candidate, int):
            return candidate
    for ref in source_refs:
        if isinstance(ref, dict) and isinstance(ref.get("number"), int):
            return int(ref["number"])
    for part in reversed(code.split(":")):
        if part.isdigit():
            return int(part)
    return None


def _item_label(purpose: int, number: int | None) -> str:
    if purpose == 0:
        return f"例 {number}" if number is not None else "例题"
    return f"Q{number}" if number is not None else "练习"


def _resolve_source(rel_path: Any) -> Path | None:
    rel = _text(rel_path).strip()
    if not rel:
        return None
    try:
        target = (ROOT / rel).resolve()
        target.relative_to(ROOT)
    except (ValueError, OSError):
        return None
    return target if target.is_file() else None


def _media_checks(media: Any) -> list[dict[str, Any]]:
    if media in (None, ""):
        return []
    if not isinstance(media, list):
        return [{"ref": media, "path": None, "exists": False, "renderable": False,
                 "error": "media 不是列表"}]
    checks: list[dict[str, Any]] = []
    for ref in media:
        if isinstance(ref, str):
            path = ref
            error = None
        elif isinstance(ref, dict):
            path = ref.get("path") or ref.get("asset_path")
            error = None if path else "缺少 path，无法验证渲染"
        else:
            path = None
            error = "格式非法"
        exists = False
        renderable = False
        if path:
            try:
                target = (ROOT / path).resolve()
                target.relative_to(ROOT)
                exists = target.is_file()
                if exists:
                    if target.suffix.lower() == ".svg":
                        try:
                            ET.parse(target)
                            renderable = True
                        except Exception as exc:  # noqa: BLE001 - surface asset issue
                            error = f"SVG 无法解析: {exc}"
                    else:
                        renderable = True
                else:
                    error = "media 文件不存在"
            except (ValueError, OSError):
                error = "media 路径非法"
        checks.append({
            "ref": ref,
            "path": path,
            "exists": exists,
            "renderable": renderable,
            "error": error,
        })
    return checks


_ITEM_SELECT = """
SELECT i.id AS item_id, i.code AS code, i.purpose AS purpose, i.status AS item_status,
       i.knowledge_point_id AS kp_id,
       iv.id AS item_version_id, iv.version AS version, iv.stem AS stem,
       iv.answer_type AS answer_type, iv.gradeable AS gradeable,
       iv.answer AS answer, iv.answer_spec AS answer_spec,
       iv.solution_steps AS solution_steps, iv.explanation AS explanation,
       iv.media AS media, iv.source_refs AS source_refs,
       iv.provenance AS provenance, iv.status AS status, iv.is_current AS is_current,
       iv.reviewed_by AS reviewed_by, iv.reviewed_at AS reviewed_at,
       iv.review_note AS review_note,
       kp.chapter_id AS chapter_id, kp.anchor AS kp_anchor, kp.title AS kp_title,
       kp.ordinal AS kp_ordinal, kp.is_teachable AS kp_is_teachable,
       kp.assessment_mode AS kp_assessment_mode, kp.threshold AS kp_threshold,
       kp.min_evidence AS kp_min_evidence,
       c.code AS chapter_code, c.title AS chapter_title, c.rel_path AS chapter_rel_path,
       s.name AS subject
FROM item i
JOIN item_version iv ON iv.item_id=i.id
JOIN knowledge_point kp ON kp.id=i.knowledge_point_id
JOIN chapter c ON c.id=kp.chapter_id
JOIN subject s ON s.id=c.subject_id
"""

_ITEM_ORDER = " ORDER BY i.purpose, i.id"


class WorkbenchReader:
    def __init__(self, db: sqlite3.Connection, tenant_id: int, teacher_id: int):
        self.db = db
        self.tenant_id = tenant_id
        self.teacher_id = teacher_id

    # ------------------------------------------------------------ chapters

    def published_chapters(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            """SELECT c.id, c.code, c.title, c.rel_path, s.name AS subject,
                      (SELECT COUNT(*) FROM knowledge_point kp WHERE kp.chapter_id=c.id) AS kp_count,
                      (SELECT COUNT(*) FROM item i JOIN knowledge_point kp ON kp.id=i.knowledge_point_id
                       WHERE kp.chapter_id=c.id) AS item_count,
                      (SELECT COUNT(*) FROM item i JOIN item_version iv ON iv.item_id=i.id
                         JOIN knowledge_point kp ON kp.id=i.knowledge_point_id
                       WHERE kp.chapter_id=c.id AND iv.status=3) AS pending_count,
                      (SELECT COUNT(*) FROM item i JOIN item_version iv ON iv.item_id=i.id
                         JOIN knowledge_point kp ON kp.id=i.knowledge_point_id
                       WHERE kp.chapter_id=c.id AND iv.status=4 AND iv.is_current=1) AS approved_count
               FROM chapter c JOIN subject s ON s.id=c.subject_id
               WHERE c.status=1 AND s.status=0
               ORDER BY s.id, c.ordinal"""
        ).fetchall()
        return [
            {
                "id": row["code"],
                "code": row["code"],
                "title": row["title"],
                "subject": row["subject"],
                "rel_path": row["rel_path"],
                "kp_count": int(row["kp_count"]),
                "item_count": int(row["item_count"]),
                "pending_count": int(row["pending_count"]),
                "approved_count": int(row["approved_count"]),
                "source_available": _resolve_source(row["rel_path"]) is not None,
            }
            for row in rows
        ]

    def chapter_row(self, chapter_code: str) -> dict[str, Any] | None:
        row = self.db.execute(
            """SELECT c.id, c.code, c.title, c.rel_path, s.name AS subject
               FROM chapter c JOIN subject s ON s.id=c.subject_id
               WHERE c.code=? AND c.status=1 AND s.status=0""",
            (chapter_code,),
        ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "code": row["code"],
            "title": row["title"],
            "subject": row["subject"],
            "rel_path": row["rel_path"],
            "source_available": _resolve_source(row["rel_path"]) is not None,
        }

    # ------------------------------------------------------------ students

    def authorized_students(self, student_ids: tuple[int, ...]) -> dict[str, str]:
        if not student_ids:
            return {}
        slots = ",".join("?" for _ in student_ids)
        return {
            str(row["id"]): row["display_name"] or f"学生 {row['id']}"
            for row in self.db.execute(
                f"""SELECT id, display_name FROM app_user
                    WHERE tenant_id=? AND role=0 AND status=0 AND id IN ({slots})
                    ORDER BY id""",
                (self.tenant_id, *student_ids),
            )
        }

    def student_overview(self, student_ids: tuple[int, ...], now_ms: int) -> dict[str, Any]:
        students = self.authorized_students(student_ids)
        result = []
        for sid, name in students.items():
            rows = self.db.execute(
                """SELECT a.verdict, r.started_at, r.finished_at
                   FROM lesson_session l
                   JOIN answer a ON a.lesson_session_id=l.id
                     AND a.tenant_id=l.tenant_id AND a.student_id=l.student_id
                   JOIN chapter c ON c.id=l.chapter_id AND c.status=1
                   JOIN subject s ON s.id=c.subject_id AND s.status=0
                   LEFT JOIN answer_regrade r ON r.submission_id=a.submission_id
                   WHERE l.tenant_id=? AND l.student_id=? AND a.source IN (0, 2)""",
                (self.tenant_id, int(sid)),
            ).fetchall()
            pending = awaiting = 0
            for row in rows:
                if int(row["verdict"]) not in (2, 4, 5):
                    continue
                pending += 1
                started = row["started_at"]
                if started is not None and (
                    row["finished_at"] is not None or now_ms - int(started) >= 300_000
                ):
                    awaiting += 1
            result.append({
                "id": sid,
                "display_name": name,
                "pending_count": pending,
                "awaiting_review_count": awaiting,
            })
        chapters = [
            {"id": row["code"], "title": row["title"], "subject": row["subject"]}
            for row in self.published_chapters()
        ]
        return {"students": result, "chapters": chapters}

    # ------------------------------------------------------------ content

    def _chapter_visuals(self, chapter_id: int, kp_id: int | None = None) -> list[dict[str, Any]]:
        sql = (
            "SELECT id, code, ordinal, kind, renderer, description, path "
            "FROM visual WHERE chapter_id=?"
        )
        params: list[Any] = [chapter_id]
        if kp_id is not None:
            sql += " AND knowledge_point_id=?"
            params.append(kp_id)
        sql += " ORDER BY ordinal, id"
        visuals = []
        for row in self.db.execute(sql, params).fetchall():
            kind_int = int(row["kind"])
            kind = VISUAL_KIND_NAMES.get(kind_int, "unknown")
            visuals.append({
                "id": f"v_{row['id']}",
                "visual_id": int(row["id"]),
                "code": row["code"],
                "ordinal": int(row["ordinal"]),
                "kind": kind,
                "renderer": row["renderer"],
                "description": _text(row["description"]),
                "path": row["path"],
                "url": _visual_url(row["path"]),
                "supported": kind in ("svg", "html"),
            })
        return visuals

    def _kp_equations(self, kp_id: int) -> list[dict[str, Any]]:
        equations = []
        for row in self.db.execute(
            """SELECT id, code, ordinal, format, body, asset_path, plain, alt_text
               FROM equation WHERE knowledge_point_id=? ORDER BY ordinal, id""",
            (kp_id,),
        ).fetchall():
            fmt = int(row["format"])
            text = _text(row["plain"]) or _text(row["body"]) or _text(row["alt_text"])
            equations.append({
                "id": int(row["id"]),
                "code": row["code"],
                "ordinal": int(row["ordinal"]),
                "format": fmt,
                "format_name": EQUATION_FORMAT_NAMES.get(fmt, "unknown"),
                "body": _text(row["body"]),
                "plain": _text(row["plain"]),
                "alt_text": row["alt_text"],
                "asset_path": row["asset_path"],
                "text": text,
            })
        return equations

    def _kp_blocks(self, kp_id: int) -> list[dict[str, Any]]:
        blocks = []
        for row in self.db.execute(
            """SELECT id, code, ordinal, kind, text, tex, payload, equation_id
               FROM lesson_block WHERE knowledge_point_id=? ORDER BY ordinal, id""",
            (kp_id,),
        ).fetchall():
            kind = int(row["kind"])
            payload = _json_loads(row["payload"], None)
            blocks.append({
                "id": int(row["id"]),
                "code": row["code"],
                "ordinal": int(row["ordinal"]),
                "kind": kind,
                "kind_name": BLOCK_KIND_NAMES.get(kind, "paragraph"),
                "text": _text(row["text"]),
                "tex": row["tex"],
                "payload": payload if isinstance(payload, (dict, list)) else None,
                "equation_id": row["equation_id"],
            })
        return blocks

    def _item_summary(self, row: sqlite3.Row) -> dict[str, Any]:
        provenance = _parse_provenance(row["provenance"])
        source_refs = _json_loads(row["source_refs"], [])
        if not isinstance(source_refs, list):
            source_refs = []
        media = _json_loads(row["media"], [])
        if not isinstance(media, list):
            media = []
        purpose = int(row["purpose"])
        number = _item_number(provenance, source_refs, _text(row["code"]))
        status = int(row["status"])
        item_status = int(row["item_status"])
        is_current = int(row["is_current"])
        review = _review_block(
            provenance, status=status, is_current=is_current, item_status=item_status
        )
        return {
            "id": f"iv_{row['item_version_id']}",
            "item_version_id": int(row["item_version_id"]),
            "item_id": int(row["item_id"]),
            "code": _text(row["code"]),
            "kind": "example" if purpose == 0 else "practice",
            "purpose": purpose,
            "number": number,
            "label": _item_label(purpose, number),
            "title": _text(provenance.get("title")),
            "chapter": {
                "id": row["chapter_code"],
                "code": row["chapter_code"],
                "title": row["chapter_title"],
            },
            "knowledge_point": {
                "id": f"kp_{row['kp_id']}",
                "kp_id": int(row["kp_id"]),
                "anchor": row["kp_anchor"],
                "title": row["kp_title"],
                "ordinal": int(row["kp_ordinal"]),
            },
            "stem": _text(row["stem"]),
            "answer_type": int(row["answer_type"]),
            "answer_type_name": ANSWER_TYPE_NAMES.get(int(row["answer_type"]), "unknown"),
            "gradeable": int(row["gradeable"]),
            "status": status,
            "is_current": bool(is_current),
            "item_status": item_status,
            "retired": item_status == 1,
            "review_status": review["review_status"],
            "review_status_label": review["review_status_label"],
            "decision": review["decision"],
            "decision_label": review["decision_label"],
            "decided_by": review["decided_by"],
            "review_note": row["review_note"],
            "reviewed_by": row["reviewed_by"],
            "reviewed_at": row["reviewed_at"],
            "exceptions": review["exceptions"],
            "advisories": review["advisories"],
            "rules_passed": review["rules_passed"],
            "checks": review["checks"],
            "rule_set": review["rule_set"],
            "checksum": review["checksum"],
            "media": media,
            "source_refs": source_refs,
        }

    def chapter_content(self, chapter_code: str) -> dict[str, Any] | None:
        chapter = self.chapter_row(chapter_code)
        if chapter is None:
            return None
        kps = []
        for kp in self.db.execute(
            """SELECT id, code, anchor, title, ordinal, is_teachable, is_required,
                      threshold, min_evidence, assessment_mode
               FROM knowledge_point WHERE chapter_id=? ORDER BY ordinal, id""",
            (chapter["id"],),
        ).fetchall():
            kp_id = int(kp["id"])
            items = [
                self._item_summary(row)
                for row in self.db.execute(
                    _ITEM_SELECT
                    + " WHERE i.knowledge_point_id=? AND c.status=1 AND s.status=0"
                    + _ITEM_ORDER,
                    (kp_id,),
                ).fetchall()
            ]
            examples = sum(1 for item in items if item["purpose"] == 0)
            practices = sum(1 for item in items if item["purpose"] == 1)
            pending = sum(1 for item in items if item["status"] == 3)
            mode = "explanation_only" if int(kp["assessment_mode"]) == 1 else "evidence"
            kps.append({
                "id": f"kp_{kp_id}",
                "kp_id": kp_id,
                "code": kp["code"],
                "anchor": kp["anchor"],
                "title": kp["title"],
                "ordinal": int(kp["ordinal"]),
                "is_teachable": bool(kp["is_teachable"]),
                "is_required": bool(kp["is_required"]),
                "assessment_mode": int(kp["assessment_mode"]),
                "mode": mode,
                "threshold": float(kp["threshold"]),
                "min_evidence": int(kp["min_evidence"]),
                "blocks": self._kp_blocks(kp_id),
                "equations": self._kp_equations(kp_id),
                "visuals": self._chapter_visuals(chapter["id"], kp_id),
                "items": items,
                "counts": {
                    "examples": examples,
                    "practices": practices,
                    "pending": pending,
                },
            })
        return {
            "id": chapter["code"],
            "code": chapter["code"],
            "title": chapter["title"],
            "subject": chapter["subject"],
            "rel_path": chapter["rel_path"],
            "source_available": chapter["source_available"],
            "knowledge_points": kps,
        }

    # ------------------------------------------------------------ item detail / history

    def _history(self, item_version_id: int) -> list[dict[str, Any]]:
        try:
            rows = self.db.execute(
                """SELECT cr.id, cr.item_version_id, cr.reviewer_id, cr.action,
                          cr.prev_status, cr.new_status, cr.prev_is_current, cr.new_is_current,
                          cr.prev_decision, cr.new_decision, cr.note, cr.request_id, cr.created_at,
                          u.display_name AS reviewer_name
                   FROM content_review cr
                   LEFT JOIN app_user u ON u.id=cr.reviewer_id
                   WHERE cr.tenant_id=? AND cr.item_version_id=?
                   ORDER BY cr.id""",
                (self.tenant_id, item_version_id),
            ).fetchall()
        except sqlite3.OperationalError:
            return []
        return [
            {
                "id": int(row["id"]),
                "item_version_id": int(row["item_version_id"]),
                "reviewer_id": int(row["reviewer_id"]),
                "reviewer_name": row["reviewer_name"],
                "action": row["action"],
                "action_label": ACTION_LABELS.get(row["action"], row["action"]),
                "prev_status": int(row["prev_status"]),
                "prev_status_label": VERSION_STATUS_LABELS.get(int(row["prev_status"]), str(row["prev_status"])),
                "new_status": int(row["new_status"]),
                "new_status_label": VERSION_STATUS_LABELS.get(int(row["new_status"]), str(row["new_status"])),
                "prev_is_current": bool(row["prev_is_current"]),
                "new_is_current": bool(row["new_is_current"]),
                "prev_decision": row["prev_decision"],
                "new_decision": row["new_decision"],
                "note": row["note"],
                "request_id": row["request_id"],
                "created_at": int(row["created_at"]),
            }
            for row in rows
        ]

    def history(self, item_version_id: int) -> list[dict[str, Any]]:
        return self._history(item_version_id)

    def item_detail(self, item_version_id: int) -> dict[str, Any] | None:
        row = self.db.execute(
            _ITEM_SELECT + " WHERE iv.id=? AND c.status=1 AND s.status=0",
            (item_version_id,),
        ).fetchone()
        if row is None:
            return None
        detail = self._item_summary(row)
        provenance = _parse_provenance(row["provenance"])
        source_refs = detail["source_refs"]
        media_checks = _media_checks(detail["media"])
        review = _review_block(
            provenance,
            status=int(row["status"]),
            is_current=int(row["is_current"]),
            item_status=int(row["item_status"]),
        )
        review.update({
            "reviewed_by": row["reviewed_by"],
            "reviewed_at": row["reviewed_at"],
            "review_note": row["review_note"],
        })
        first_ref = source_refs[0] if source_refs and isinstance(source_refs[0], dict) else {}
        source_locator = {
            "source": first_ref.get("source") or provenance.get("source") or row["chapter_rel_path"],
            "anchor": first_ref.get("anchor") or provenance.get("anchor"),
            "kind": first_ref.get("kind") or ("worked_example" if detail["purpose"] == 0 else "question"),
            "kind_label": "例题" if detail["purpose"] == 0 else "练习",
            "number": first_ref.get("number")
            if isinstance(first_ref.get("number"), int)
            else provenance.get("number"),
        }
        answer_spec = _json_loads(row["answer_spec"], {})
        if not isinstance(answer_spec, dict):
            answer_spec = {}
        stored_spec_json = json.dumps(answer_spec, ensure_ascii=False)
        supplement = {
            "answer_type": int(row["answer_type"]),
            "answer_spec": stored_spec_json,
            "item_code": _text(row["code"]),
            "version": int(row["version"]),
        }
        supplement_legacy_item(supplement)
        if supplement["answer_spec"] != stored_spec_json:
            parsed = _json_loads(supplement["answer_spec"], answer_spec)
            if isinstance(parsed, dict):
                answer_spec = parsed
        steps = _json_loads(row["solution_steps"], [])
        if not isinstance(steps, list):
            steps = []
        kp_mode = "explanation_only" if int(row["kp_assessment_mode"]) == 1 else "evidence"
        detail.update({
            "version": int(row["version"]),
            "stem": _text(row["stem"]),
            "answer": row["answer"],
            "answer_spec": answer_spec,
            "solution_steps": [str(step) for step in steps],
            "explanation": row["explanation"],
            "media_checks": media_checks,
            "provenance": provenance,
            "source_locator": source_locator,
            "source_note": provenance.get("source_note"),
            "chapter": {
                "id": row["chapter_code"],
                "code": row["chapter_code"],
                "title": row["chapter_title"],
                "subject": row["subject"],
                "rel_path": row["chapter_rel_path"],
            },
            "knowledge_point": {
                "id": f"kp_{row['kp_id']}",
                "kp_id": int(row["kp_id"]),
                "anchor": row["kp_anchor"],
                "title": row["kp_title"],
                "ordinal": int(row["kp_ordinal"]),
                "is_teachable": bool(row["kp_is_teachable"]),
                "assessment_mode": int(row["kp_assessment_mode"]),
                "mode": kp_mode,
                "min_evidence": int(row["kp_min_evidence"]),
                "threshold": float(row["kp_threshold"]),
            },
            "kp_visuals": self._chapter_visuals(int(row["chapter_id"]), int(row["kp_id"])),
            "review": review,
            "history": self._history(item_version_id),
        })
        return detail

    # ------------------------------------------------------------ audit queue

    def audit_queue(self, chapter_code: str | None = None) -> dict[str, Any]:
        chapters = self.published_chapters()
        if chapter_code is not None and not any(c["code"] == chapter_code for c in chapters):
            raise LookupError(chapter_code)
        scope_sql = (
            " FROM item i JOIN item_version iv ON iv.item_id=i.id "
            "JOIN knowledge_point kp ON kp.id=i.knowledge_point_id "
            "JOIN chapter c ON c.id=kp.chapter_id "
            "JOIN subject s ON s.id=c.subject_id "
            "WHERE c.status=1 AND s.status=0"
        )
        params: list[Any] = []
        if chapter_code is not None:
            scope_sql += " AND c.code=?"
            params.append(chapter_code)
        counts = {
            "total": 0,
            "auto_approved": 0,
            "teacher_approved": 0,
            "pending_review": 0,
            "rejected": 0,
            "retired": 0,
        }
        for row in self.db.execute(
            "SELECT i.status AS item_status, iv.status AS version_status, iv.provenance AS provenance"
            + scope_sql,
            params,
        ).fetchall():
            provenance = _parse_provenance(row["provenance"])
            review = provenance.get("review") if isinstance(provenance.get("review"), dict) else {}
            decision = review.get("decision")
            counts["total"] += 1
            if int(row["item_status"]) == 1:
                counts["retired"] += 1
            if decision == "auto_approved":
                counts["auto_approved"] += 1
            elif decision == "teacher_approved":
                counts["teacher_approved"] += 1
            if decision == "teacher_rejected" or int(row["version_status"]) == 5:
                counts["rejected"] += 1
            if int(row["version_status"]) == 3:
                counts["pending_review"] += 1

        queue_rows = self.db.execute(
            _ITEM_SELECT
            + " WHERE c.status=1 AND s.status=0 AND iv.status=3"
            + (" AND c.code=?" if chapter_code is not None else "")
            + " ORDER BY c.ordinal, kp.ordinal, i.id",
            params,
        ).fetchall()
        items = []
        for row in queue_rows:
            item = self._item_summary(row)
            history = self._history(int(row["item_version_id"]))
            item["history"] = history
            item["last_review"] = history[-1] if history else None
            items.append(item)
        return {
            "rule_set": RULE_SET,
            "chapter_code": chapter_code,
            "chapters": [
                {"id": c["id"], "title": c["title"], "subject": c["subject"]}
                for c in chapters
            ],
            "counts": counts,
            "items": items,
        }

    # ------------------------------------------------------------ original source

    def chapter_source(self, chapter_code: str) -> dict[str, Any] | None:
        chapter = self.chapter_row(chapter_code)
        if chapter is None:
            return None
        rel = _text(chapter["rel_path"]).strip()
        target = _resolve_source(rel)
        if target is None:
            raise SourceUnavailable("原教材文件不存在或路径不可用。")
        try:
            raw = target.read_bytes()
        except OSError as exc:
            raise SourceUnavailable(f"读取原教材失败：{exc}") from exc
        if len(raw) > MAX_SOURCE_BYTES:
            raise SourceUnavailable("原教材文件超过预览大小上限。")
        return {
            "chapter": {"id": chapter["code"], "title": chapter["title"]},
            "path": rel,
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "html": raw.decode("utf-8", errors="replace"),
        }


@contextmanager
def teacher_reader(db_path: str, teacher_id: int):
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        actor = db.execute(
            """SELECT u.tenant_id FROM app_user u JOIN tenant t ON t.id=u.tenant_id
               WHERE u.id=? AND u.role=1 AND u.status=0 AND t.status=0""",
            (teacher_id,),
        ).fetchone()
        if actor is None:
            yield None
            return
        yield WorkbenchReader(db, int(actor["tenant_id"]), int(teacher_id))
