"""Teacher review write-back for content items (ch23 or any published chapter).

One transaction:
- validates reviewer (active admin) and optimistic state/idempotency;
- updates item_version review fields/status (approve: status=4, is_current=1;
  changes_requested/pending_review: status=3, is_current=0);
- preserves provenance.review automatic evidence and appends teacher decision;
- appends one append-only content_review history row;
- recomputes only the affected KP's assessment_mode/min_evidence/threshold from
  active, current, approved, gradeable practices.

Never touches answer / kp_progress / lesson_session / event / turn_log.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from app.import_review import AUTO_APPROVED, PENDING_REVIEW
from app.seed import ensure_review_schema, kp_modes

ACTIONS = ("approve", "changes_requested", "pending_review")
ACTION_DECISIONS = {
    "approve": "teacher_approved",
    "changes_requested": "teacher_changes_requested",
    "pending_review": "teacher_pending_review",
}
MAX_NOTE_CHARS = 2000


class ReviewError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details


def _parse_provenance(value: Any) -> dict[str, Any]:
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return value if isinstance(value, dict) else {}


def recompute_kp_modes(conn: sqlite3.Connection, kp_id: int, now_ms: int) -> dict[str, Any]:
    """Recompute one KP's thresholds from approved current gradeable practices."""
    kp = conn.execute(
        "SELECT id, is_teachable FROM knowledge_point WHERE id=?", (kp_id,)
    ).fetchone()
    if kp is None:
        raise ReviewError("item_not_found", "知识点不存在。", status=404)
    n = 0
    if int(kp["is_teachable"]):
        n = int(conn.execute(
            """SELECT count(*) FROM item i JOIN item_version iv ON iv.item_id=i.id
               WHERE i.knowledge_point_id=? AND i.purpose=1 AND i.status=0
               AND iv.is_current=1 AND iv.status=4 AND iv.gradeable=1""",
            (kp_id,),
        ).fetchone()[0])
    mode, min_evidence, threshold = kp_modes(int(kp["is_teachable"]), n)
    conn.execute(
        "UPDATE knowledge_point SET assessment_mode=?, min_evidence=?, threshold=?, "
        "updated_at=? WHERE id=?",
        (mode, min_evidence, threshold, now_ms, kp_id),
    )
    return {
        "id": kp_id,
        "approved_practices": n,
        "assessment_mode": mode,
        "min_evidence": min_evidence,
        "threshold": threshold,
    }


def apply_review_action(
    db_path: str | Path,
    *,
    teacher_id: int,
    item_version_id: int,
    action: str,
    note: str | None = None,
    expected_status: int | None = None,
    expected_review_id: int | None = None,
    request_id: str | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Apply one teacher review action atomically; returns identifiers/status."""
    if action not in ACTIONS:
        raise ReviewError("invalid_input", "未知的审核动作。", details={"field": "action"})
    if note is not None and not isinstance(note, str):
        raise ReviewError("invalid_input", "备注必须是文本。", details={"field": "note"})
    note_clean = (note or "").strip()
    if len(note_clean) > MAX_NOTE_CHARS:
        raise ReviewError(
            "invalid_input", f"备注不能超过 {MAX_NOTE_CHARS} 个字符。", details={"field": "note"}
        )
    if action != "approve" and not note_clean:
        raise ReviewError(
            "invalid_input", "需修改或转待审时必须填写原因。", details={"field": "note"}
        )
    if request_id is not None:
        if not isinstance(request_id, str) or not (1 <= len(request_id.strip()) <= 128):
            raise ReviewError(
                "invalid_input", "request_id 格式不合法。", details={"field": "request_id"}
            )
        request_id = request_id.strip()
    if expected_status is not None and type(expected_status) is not int:
        raise ReviewError(
            "invalid_input", "expected_status 必须是整数。", details={"field": "expected_status"}
        )
    if expected_review_id is not None and type(expected_review_id) is not int:
        raise ReviewError(
            "invalid_input", "expected_review_id 必须是整数。",
            details={"field": "expected_review_id"},
        )
    now = int(now_ms if now_ms is not None else time.time() * 1000)

    conn = sqlite3.connect(str(db_path), timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA busy_timeout = 10000")
        conn.execute("PRAGMA foreign_keys = ON")
        ensure_review_schema(conn)
        conn.execute("BEGIN IMMEDIATE")
        try:
            actor = conn.execute(
                """SELECT u.tenant_id FROM app_user u JOIN tenant t ON t.id=u.tenant_id
                   WHERE u.id=? AND u.role=1 AND u.status=0 AND t.status=0""",
                (teacher_id,),
            ).fetchone()
            if actor is None:
                raise ReviewError("forbidden", "当前账号不是有效的教师/管理员。", status=403)
            tenant_id = int(actor["tenant_id"])

            # Idempotency lookup precedes optimistic checks (like action_id replay).
            if request_id is not None:
                existing = conn.execute(
                    "SELECT * FROM content_review WHERE tenant_id=? AND request_id=?",
                    (tenant_id, request_id),
                ).fetchone()
                if existing is not None:
                    same = (
                        int(existing["item_version_id"]) == int(item_version_id)
                        and existing["action"] == action
                        and (existing["note"] or "") == note_clean
                    )
                    if not same:
                        raise ReviewError(
                            "idempotency_conflict",
                            "该 request_id 已用于不同的审核请求。",
                            status=409,
                            details={"review_id": int(existing["id"])},
                        )
                    conn.execute("ROLLBACK")
                    return {
                        "replayed": True,
                        "review_id": int(existing["id"]),
                        "item_version_id": int(item_version_id),
                        "tenant_id": tenant_id,
                        "status": int(existing["new_status"]),
                        "is_current": int(existing["new_is_current"]),
                        "decision": existing["new_decision"],
                    }

            row = conn.execute(
                """SELECT i.id AS item_id, i.code AS code, i.purpose AS purpose,
                          i.status AS item_status, kp.id AS kp_id,
                          kp.chapter_id AS chapter_id,
                          iv.id AS id, iv.status AS status, iv.is_current AS is_current,
                          iv.provenance AS provenance
                   FROM item i
                   JOIN item_version iv ON iv.item_id=i.id
                   JOIN knowledge_point kp ON kp.id=i.knowledge_point_id
                   JOIN chapter c ON c.id=kp.chapter_id
                   JOIN subject s ON s.id=c.subject_id
                   WHERE iv.id=? AND c.status=1 AND s.status=0""",
                (item_version_id,),
            ).fetchone()
            if row is None:
                raise ReviewError("item_not_found", "题目不存在或所在章节未发布。", status=404)

            latest = conn.execute(
                "SELECT id FROM content_review WHERE tenant_id=? AND item_version_id=? "
                "ORDER BY id DESC LIMIT 1",
                (tenant_id, item_version_id),
            ).fetchone()
            latest_review_id = int(latest["id"]) if latest else 0
            current_status = int(row["status"])
            current_is_current = int(row["is_current"])
            if expected_status is not None and expected_status != current_status:
                raise ReviewError(
                    "review_conflict",
                    "题目审核状态已变化，请刷新后重试。",
                    status=409,
                    details={
                        "current_status": current_status,
                        "current_is_current": current_is_current,
                        "latest_review_id": latest_review_id,
                        "reason": "status_changed",
                    },
                )
            if expected_review_id is not None and expected_review_id != latest_review_id:
                raise ReviewError(
                    "review_conflict",
                    "题目已有新的审核记录，请刷新后重试。",
                    status=409,
                    details={
                        "current_status": current_status,
                        "current_is_current": current_is_current,
                        "latest_review_id": latest_review_id,
                        "reason": "history_changed",
                    },
                )

            provenance = _parse_provenance(row["provenance"])
            review = provenance.get("review")
            if not isinstance(review, dict):
                review = {}
            else:
                review = dict(review)
            prev_decision = review.get("decision")
            if review.get("decided_by") != "teacher" and prev_decision in (
                AUTO_APPROVED, PENDING_REVIEW
            ):
                review.setdefault("auto_decision", prev_decision)
                review.setdefault("auto_decided_by", review.get("decided_by") or "auto_rules")

            new_decision = ACTION_DECISIONS[action]
            if action == "approve":
                new_status, new_is_current = 4, 1
                # Contract §5: old current version becomes superseded.
                for old in conn.execute(
                    "SELECT id FROM item_version WHERE item_id=? AND id<>? AND is_current=1",
                    (row["item_id"], item_version_id),
                ).fetchall():
                    conn.execute(
                        "UPDATE item_version SET status=6, is_current=0 WHERE id=?",
                        (int(old["id"]),),
                    )
            else:
                new_status, new_is_current = 3, 0

            review.update({
                "decided_by": "teacher",
                "decision": new_decision,
                "teacher_action": action,
                "teacher_note": note_clean or None,
                "teacher_reviewed_by": int(teacher_id),
                "teacher_reviewed_at": now,
            })
            provenance["review"] = review
            review_note = note_clean or "teacher approved"
            conn.execute(
                """UPDATE item_version
                   SET status=?, is_current=?, reviewed_by=?, reviewed_at=?,
                       review_note=?, provenance=?
                   WHERE id=?""",
                (
                    new_status,
                    new_is_current,
                    int(teacher_id),
                    now,
                    review_note,
                    json.dumps(provenance, ensure_ascii=False),
                    item_version_id,
                ),
            )
            cur = conn.execute(
                """INSERT INTO content_review(
                     tenant_id, item_version_id, reviewer_id, action,
                     prev_status, new_status, prev_is_current, new_is_current,
                     prev_decision, new_decision, note, request_id, created_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    tenant_id,
                    item_version_id,
                    int(teacher_id),
                    action,
                    current_status,
                    new_status,
                    current_is_current,
                    new_is_current,
                    prev_decision,
                    new_decision,
                    note_clean or None,
                    request_id,
                    now,
                ),
            )
            review_id = int(cur.lastrowid)
            kp = recompute_kp_modes(conn, int(row["kp_id"]), now)
            conn.execute("COMMIT")
            return {
                "replayed": False,
                "review_id": review_id,
                "item_version_id": item_version_id,
                "tenant_id": tenant_id,
                "status": new_status,
                "is_current": new_is_current,
                "decision": new_decision,
                "kp": kp,
                "reviewed_by": int(teacher_id),
                "reviewed_at": now,
                "note": note_clean or None,
            }
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
