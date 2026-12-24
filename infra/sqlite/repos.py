"""SQLite 版 7 个 repository adapter。

约定：
- SQL 只出现在这一层；domain/graph 只依赖 `domain.repositories` 的 Protocol。
- 枚举按 INTEGER 存取，时间按 epoch ms 存取。
- 写操作使用短事务（`with self.conn`）提交；读操作直接查询。
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from infra.item_rules import supplement_legacy_item
from domain.lesson_cycles import next_round
from domain.practice_evidence import first_attempt_projection, practice_support
from domain.enums import EventName, KPStatus, LessonStatus, Verdict
from domain.repositories import Repos, Row
from infra.sqlite.plan_store import SqlitePlanRepo, ensure_plan_schema


def _now_ms() -> int:
    return int(time.time() * 1000)


def _dict(row: sqlite3.Row | None) -> Row | None:
    return dict(row) if row is not None else None


def _dicts(rows: list[sqlite3.Row]) -> list[Row]:
    return [dict(row) for row in rows]


class SqliteSessionRepo:
    """lesson_session（课次）读写。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def expire_stale(self, now_ms: int, grace_s: int = 60) -> int:
        """只过期从未开始且已超时的 scheduled 课次。

        active 课次即使超过 40 分钟 + grace 也不静默过期：学生仍可 resume，
        由 `summary` 写 lesson_summary、发 lesson_timeout 事件并以 timeout 结束。
        """
        with self.conn:
            cur = self.conn.execute(
                "UPDATE lesson_session SET status=?, updated_at=? "
                "WHERE status=? AND started_at IS NULL "
                "AND created_at + time_budget_s * 1000 + ? * 1000 < ?",
                (
                    int(LessonStatus.EXPIRED),
                    now_ms,
                    int(LessonStatus.SCHEDULED),
                    grace_s,
                    now_ms,
                ),
            )
            return cur.rowcount

    def get_active(self, student_id: int, chapter_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM lesson_session "
            "WHERE student_id=? AND chapter_id=? AND status=? "
            "ORDER BY id DESC LIMIT 1",
            (student_id, chapter_id, int(LessonStatus.ACTIVE)),
        ).fetchone()
        return _dict(row)

    def get(self, lesson_session_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM lesson_session WHERE id=?",
            (lesson_session_id,),
        ).fetchone()
        return _dict(row)

    def create(
        self,
        *,
        tenant_id: int,
        student_id: int,
        product_id: int,
        chapter_id: int,
        time_budget_s: int,
        credits_charged: int,
        started_at: int,
        ends_at: int,
        plan_version_id: int | None = None,
        plan_limited: bool = False,
    ) -> int:
        now = _now_ms()
        session_cols = {row[1] for row in self.conn.execute("PRAGMA table_info(lesson_session)")}
        has_plan = "plan_version_id" in session_cols
        columns = [
            "tenant_id", "student_id", "product_id", "chapter_id", "status",
            "started_at", "ends_at", "time_budget_s", "remaining_s",
            "credits_charged", "created_at", "updated_at",
        ]
        values: list[Any] = [
            tenant_id, student_id, product_id, chapter_id, int(LessonStatus.ACTIVE),
            started_at, ends_at, time_budget_s, time_budget_s, credits_charged,
            now, now,
        ]
        if has_plan:
            columns.append("plan_version_id")
            values.append(plan_version_id)
        if "plan_limited" in session_cols:
            columns.append("plan_limited")
            values.append(int(bool(plan_limited)))
        placeholders = ",".join("?" for _ in columns)
        with self.conn:
            cur = self.conn.execute(
                f"INSERT INTO lesson_session({','.join(columns)}) VALUES ({placeholders})",
                values,
            )
            return int(cur.lastrowid)

    def update(self, lesson_session_id: int, **fields: Any) -> None:
        allowed = {
            "status", "started_at", "ends_at", "remaining_s",
            "credits_charged", "ended_reason", "version", "last_seq",
            "plan_version_id", "updated_at",
        }
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return
        if "updated_at" not in updates:
            updates["updated_at"] = _now_ms()
        assignments = ", ".join(f"{key}=?" for key in updates)
        with self.conn:
            self.conn.execute(
                f"UPDATE lesson_session SET {assignments} WHERE id=?",
                [*updates.values(), lesson_session_id],
            )


class SqliteProgressRepo:
    """kp_progress（教学游标 + 掌握投影）。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def get(self, student_id: int, kp_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM kp_progress WHERE student_id=? AND kp_id=?",
            (student_id, kp_id),
        ).fetchone()
        return _dict(row)

    def list_for_chapter(self, student_id: int, chapter_id: int) -> list[Row]:
        rows = self.conn.execute(
            "SELECT p.*, kp.assessment_mode FROM kp_progress p "
            "JOIN knowledge_point kp ON kp.id = p.kp_id "
            "WHERE p.student_id=? AND p.chapter_id=? "
            "ORDER BY kp.ordinal",
            (student_id, chapter_id),
        ).fetchall()
        return _dicts(rows)

    def chapter_progress(self, student_id: int, chapter_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM v_chapter_progress WHERE student_id=? AND chapter_id=?",
            (student_id, chapter_id),
        ).fetchone()
        return _dict(row)

    def seed_for_chapter(self, student_id: int, chapter_id: int) -> None:
        user = self.conn.execute(
            "SELECT tenant_id FROM app_user WHERE id=?",
            (student_id,),
        ).fetchone()
        if user is None:
            raise ValueError(f"app_user 不存在：{student_id}")
        tenant_id = int(user["tenant_id"])
        kps = self.conn.execute(
            "SELECT id FROM knowledge_point "
            "WHERE chapter_id=? AND is_teachable=1 ORDER BY ordinal",
            (chapter_id,),
        ).fetchall()
        now = _now_ms()
        with self.conn:
            for kp in kps:
                self.conn.execute(
                    "INSERT OR IGNORE INTO kp_progress("
                    "tenant_id,student_id,chapter_id,kp_id,status,updated_at"
                    ") VALUES (?,?,?,?,?,?)",
                    (
                        tenant_id,
                        student_id,
                        chapter_id,
                        int(kp["id"]),
                        int(KPStatus.PENDING),
                        now,
                    ),
                )

    def upsert(self, student_id: int, kp_id: int, **fields: Any) -> None:
        allowed = {
            "status", "cycle", "strategy", "current_item_id", "phase",
            "attempts", "replans", "correct_n", "wrong_n", "evidence_n",
            "level", "state_version", "updated_at",
        }
        updates = {key: value for key, value in fields.items() if key in allowed}
        updates.setdefault("updated_at", _now_ms())
        if "status" in updates:
            updates["status"] = int(updates["status"])

        existing = self.get(student_id, kp_id)
        if existing is None:
            user = self.conn.execute(
                "SELECT tenant_id FROM app_user WHERE id=?",
                (student_id,),
            ).fetchone()
            kp = self.conn.execute(
                "SELECT chapter_id FROM knowledge_point WHERE id=?",
                (kp_id,),
            ).fetchone()
            if user is None or kp is None:
                raise ValueError(f"无法为 student={student_id} kp={kp_id} 建进度")
            columns = ["tenant_id", "student_id", "chapter_id", "kp_id", *updates.keys()]
            values = [
                int(user["tenant_id"]),
                student_id,
                int(kp["chapter_id"]),
                kp_id,
                *updates.values(),
            ]
            placeholders = ",".join("?" for _ in columns)
            with self.conn:
                self.conn.execute(
                    f"INSERT INTO kp_progress({','.join(columns)}) VALUES ({placeholders})",
                    values,
                )
            return

        assignments = ", ".join(f"{key}=?" for key in updates)
        with self.conn:
            self.conn.execute(
                f"UPDATE kp_progress SET {assignments} WHERE student_id=? AND kp_id=?",
                [*updates.values(), student_id, kp_id],
            )

    def mark(self, student_id: int, kp_id: int, status: KPStatus) -> None:
        status_value = int(status)
        row = self.get(student_id, kp_id)
        if row is None:
            self.upsert(student_id, kp_id, status=status_value)
            return
        now = _now_ms()
        with self.conn:
            if status_value == int(KPStatus.CURRENT):
                # 同一学生同章只能有一个 current，先清掉旧的 current。
                self.conn.execute(
                    "UPDATE kp_progress SET status=?, updated_at=? "
                    "WHERE student_id=? AND chapter_id=? AND status=? AND kp_id<>?",
                    (
                        int(KPStatus.PENDING),
                        now,
                        student_id,
                        int(row["chapter_id"]),
                        int(KPStatus.CURRENT),
                        kp_id,
                    ),
                )
            self.conn.execute(
                "UPDATE kp_progress SET status=?, updated_at=?, "
                "state_version=state_version+1 WHERE student_id=? AND kp_id=?",
                (status_value, now, student_id, kp_id),
            )


class SqliteItemRepo:
    """item / item_version（题库）。"""

    _SELECT = (
        "SELECT iv.*, i.knowledge_point_id AS knowledge_point_id, "
        "i.purpose AS purpose, i.difficulty AS difficulty, "
        "i.skill_tags AS skill_tags, i.code AS item_code, "
        "i.status AS item_status, iv.id AS item_version_id "
        "FROM item i JOIN item_version iv ON iv.item_id = i.id "
    )

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    @staticmethod
    def _row(row: sqlite3.Row | None) -> Row | None:
        data = _dict(row)
        if data is None:
            return None
        supplement_legacy_item(data)
        provenance = data.get("provenance")
        if isinstance(provenance, str) and provenance.strip():
            try:
                parsed = json.loads(provenance)
                if isinstance(parsed, dict):
                    data["title"] = str(parsed.get("title") or "")
            except json.JSONDecodeError:
                pass
        return data

    def approved_for_kp(
        self, kp_id: int, purpose: Any | None = None
    ) -> list[Row]:
        sql = (
            self._SELECT
            + "WHERE i.knowledge_point_id=? AND i.status=0 "
            "AND iv.is_current=1 AND iv.status=4 "
        )
        params: list[Any] = [kp_id]
        if purpose is not None:
            sql += "AND i.purpose=? "
            params.append(int(purpose))
        sql += "ORDER BY i.id"
        rows = self.conn.execute(sql, params).fetchall()
        return [self._row(row) for row in rows if row is not None]  # type: ignore[misc]

    def approved_for_chapter(
        self, chapter_id: int, purpose: Any | None = None
    ) -> list[Row]:
        sql = (
            self._SELECT
            + "JOIN knowledge_point kp ON kp.id = i.knowledge_point_id "
            "WHERE kp.chapter_id=? AND i.status=0 "
            "AND iv.is_current=1 AND iv.status=4 "
        )
        params: list[Any] = [chapter_id]
        if purpose is not None:
            sql += "AND i.purpose=? "
            params.append(int(purpose))
        sql += "ORDER BY kp.ordinal, i.id"
        rows = self.conn.execute(sql, params).fetchall()
        return [self._row(row) for row in rows if row is not None]  # type: ignore[misc]

    def by_version_id(self, item_version_id: int) -> Row | None:
        row = self.conn.execute(
            self._SELECT + "WHERE iv.id=?",
            (item_version_id,),
        ).fetchone()
        return self._row(row)

    def example_for_kp(self, kp_id: int) -> Row | None:
        items = self.approved_for_kp(kp_id, purpose=0)
        return items[0] if items else None


class SqliteContentRepo:
    """课程内容：知识点、讲义块、公式、图示、科目。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def subject(self, chapter_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT s.* FROM subject s JOIN chapter c ON c.subject_id=s.id "
            "WHERE c.id=?",
            (chapter_id,),
        ).fetchone()
        return _dict(row)

    def kp(self, kp_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM knowledge_point WHERE id=?",
            (kp_id,),
        ).fetchone()
        return _dict(row)

    def blocks(self, kp_id: int) -> list[Row]:
        rows = self.conn.execute(
            "SELECT * FROM lesson_block WHERE knowledge_point_id=? ORDER BY ordinal",
            (kp_id,),
        ).fetchall()
        result: list[Row] = []
        for row in rows:
            data = dict(row)
            payload: Any = None
            if data.get("payload"):
                try:
                    payload = json.loads(data["payload"])
                except json.JSONDecodeError:
                    payload = None
            title = ""
            if isinstance(payload, dict):
                title = str(payload.get("title") or "")
            if not title and int(data.get("kind", 2)) in (0, 1):
                title = str(data.get("text") or "")
            if not title:
                text = str(data.get("text") or "")
                title = text.splitlines()[0][:60] if text else str(data.get("code") or "")
            data["title"] = title
            data["kp_id"] = data.get("knowledge_point_id")
            result.append(data)
        return result

    def equations(self, kp_id: int) -> list[Row]:
        rows = self.conn.execute(
            "SELECT * FROM equation WHERE knowledge_point_id=? ORDER BY ordinal",
            (kp_id,),
        ).fetchall()
        result = _dicts(rows)
        for row in result:
            row["kp_id"] = row.get("knowledge_point_id")
        return result

    def visuals(self, kp_id: int) -> list[Row]:
        rows = self.conn.execute(
            "SELECT * FROM visual WHERE knowledge_point_id=? ORDER BY ordinal",
            (kp_id,),
        ).fetchall()
        result = _dicts(rows)
        for row in result:
            row["kp_id"] = row.get("knowledge_point_id")
        return result


class SqliteAnswerRepo:
    """answer（作答证据）。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def insert(
        self,
        *,
        submission_id: str,
        tenant_id: int,
        student_id: int,
        lesson_session_id: int,
        item_version_id: int,
        cycle: int,
        attempt_no: int,
        strategy: int,
        submitted: str,
        verdict: int,
        score: float | None,
        source: int,
        time_s: float,
        trace_id: str | None,
        created_at: int,
    ) -> int:
        existing = self.conn.execute(
            "SELECT id FROM answer WHERE submission_id=?",
            (submission_id,),
        ).fetchone()
        if existing is not None:
            return int(existing["id"])
        try:
            with self.conn:
                cur = self.conn.execute(
                    "INSERT INTO answer("
                    "submission_id,tenant_id,student_id,lesson_session_id,"
                    "item_version_id,cycle,attempt_no,strategy,submitted,verdict,"
                    "score,source,time_s,trace_id,created_at"
                    ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        submission_id,
                        tenant_id,
                        student_id,
                        lesson_session_id,
                        item_version_id,
                        cycle,
                        attempt_no,
                        strategy,
                        submitted,
                        int(verdict),
                        score,
                        int(source),
                        time_s,
                        trace_id,
                        created_at,
                    ),
                )
                return int(cur.lastrowid)
        except sqlite3.IntegrityError:
            # 同一 item/cycle/attempt/source 已存在（可能 submission_id 不同）：幂等返回旧行。
            row = self.conn.execute(
                "SELECT id FROM answer WHERE student_id=? AND lesson_session_id=? "
                "AND item_version_id=? AND cycle=? AND attempt_no=? AND source=?",
                (
                    student_id,
                    lesson_session_id,
                    item_version_id,
                    cycle,
                    attempt_no,
                    int(source),
                ),
            ).fetchone()
            if row is not None:
                return int(row["id"])
            raise

    def get_by_submission_id(self, submission_id: str) -> Row | None:
        """按确定性 submission_id 取作答行（含待判记录）。"""
        row = self.conn.execute(
            "SELECT * FROM answer WHERE submission_id=?",
            (submission_id,),
        ).fetchone()
        return _dict(row)

    def lesson_regrades(self, student_id: int, lesson_id: int) -> list[Row]:
        rows = self.conn.execute(
            """SELECT a.*, i.knowledge_point_id AS kp_id, r.started_at, r.finished_at, r.feedback
               FROM answer a JOIN item_version v ON v.id=a.item_version_id
               JOIN item i ON i.id=v.item_id
               LEFT JOIN answer_regrade r ON r.submission_id=a.submission_id
               WHERE a.student_id=? AND a.lesson_session_id=? AND a.source=0
                 AND (a.verdict IN (2,4) OR r.submission_id IS NOT NULL)
               ORDER BY a.created_at, a.id""", (student_id, lesson_id),
        )
        return _dicts(rows.fetchall())

    def list_pending(
        self,
        student_id: int,
        *,
        kp_id: int | None = None,
        lesson_session_id: int | None = None,
        cycle: int | None = None,
        source: int | None = None,
    ) -> list[Row]:
        """列出待判作答（verdict=needs_judge/error），保留原提交与定位元数据。"""
        sql = (
            "SELECT a.*, i.knowledge_point_id AS kp_id FROM answer a "
            "JOIN item_version iv ON iv.id = a.item_version_id "
            "JOIN item i ON i.id = iv.item_id "
            "WHERE a.student_id=? AND a.verdict IN (?, ?) "
        )
        params: list[Any] = [
            student_id,
            int(Verdict.NEEDS_JUDGE),
            int(Verdict.ERROR),
        ]
        if kp_id is not None:
            sql += "AND i.knowledge_point_id=? "
            params.append(kp_id)
        if lesson_session_id is not None:
            sql += "AND a.lesson_session_id=? "
            params.append(lesson_session_id)
        if cycle is not None:
            sql += "AND a.cycle=? "
            params.append(cycle)
        if source is not None:
            sql += "AND a.source=? "
            params.append(int(source))
        sql += "ORDER BY a.created_at, a.id"
        return _dicts(self.conn.execute(sql, params).fetchall())

    def list_for_kp(
        self, student_id: int, kp_id: int, cycle: int | None = None
    ) -> list[Row]:
        sql = (
            "SELECT a.* FROM answer a "
            "JOIN item_version iv ON iv.id = a.item_version_id "
            "JOIN item i ON i.id = iv.item_id "
            "WHERE a.student_id=? AND i.knowledge_point_id=? "
        )
        params: list[Any] = [student_id, kp_id]
        if cycle is not None:
            sql += "AND a.cycle=? "
            params.append(cycle)
        sql += "ORDER BY a.created_at, a.id"
        return _dicts(self.conn.execute(sql, params).fetchall())

    def first_attempts(self, student_id: int, kp_id: int, cycle: int) -> list[Row]:
        rows = self.list_for_kp(student_id, kp_id, cycle)
        return [row for row in rows if int(row.get("attempt_no") or 0) == 1]


class SqliteMemoryRepo:
    """student_memory（长期记忆）。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def load_pack(
        self, student_id: int, kp_id: int | None, limit: int = 10,
        *, chapter_id: int | None = None,
    ) -> list[Row]:
        """按类别取记忆包：当前 KP 条目 + 最近 1–2 条 summary + confirmed 偏好。

        分类查询后再合并，避免大量 lesson_summary 把当前 KP 记忆/偏好挤出 limit。
        """
        if limit <= 0:
            return []
        rows: list[Row] = []
        seen_ids: set[int] = set()

        def add(items: list[Row]) -> None:
            for item in items:
                row_id = int(item["id"])
                if row_id in seen_ids:
                    continue
                seen_ids.add(row_id)
                rows.append(item)

        # 最近 summary：教学记忆需要 2 条；纯 review_prev 调用时保留最近 5 条。
        scope = ""
        params = [student_id]
        if kp_id is not None:
            scope = "AND chapter_id=(SELECT chapter_id FROM knowledge_point WHERE id=?) "
            params.append(kp_id)
        elif chapter_id is not None:
            scope = "AND chapter_id=? "
            params.append(chapter_id)
        summary_limit = min(limit, 2 if kp_id is not None else 5)
        add(
            _dicts(
                self.conn.execute(
                    "SELECT * FROM student_memory WHERE student_id=? "
                    "AND kind=3 AND status NOT IN (2, 3) "
                    f"{scope}ORDER BY last_seen_at DESC, id DESC LIMIT ?",
                    (*params, summary_limit),
                ).fetchall()
            )
        )

        # confirmed 偏好：最多 3 条，且不超过剩余额度。
        remaining = max(0, limit - len(rows))
        pref_limit = min(3, remaining)
        if pref_limit > 0:
            add(
                _dicts(
                    self.conn.execute(
                        "SELECT * FROM student_memory WHERE student_id=? "
                        "AND kind=1 AND status=1 "
                        "ORDER BY last_seen_at DESC, id DESC LIMIT ?",
                        (student_id, pref_limit),
                    ).fetchall()
                )
            )

        # 当前 KP 的 misconception/strategy_effect 等，用剩余额度。
        if kp_id is not None:
            remaining = max(0, limit - len(rows))
            if remaining > 0:
                add(
                    _dicts(
                        self.conn.execute(
                            "SELECT * FROM student_memory WHERE student_id=? "
                            "AND kp_id=? AND status NOT IN (2, 3) "
                            "ORDER BY last_seen_at DESC, id DESC LIMIT ?",
                            (student_id, kp_id, remaining),
                        ).fetchall()
                    )
                )

        rows.sort(key=lambda item: (int(item.get("last_seen_at") or 0), int(item.get("id") or 0)), reverse=True)
        return rows[:limit]

    def upsert(
        self,
        *,
        tenant_id: int,
        student_id: int,
        kind: int,
        memory_key: str,
        content: str,
        structured: str | None,
        confidence: float,
        evidence_count: int,
        source: int,
        status: int,
        chapter_id: int | None = None,
        kp_id: int | None = None,
        last_seen_at: int,
    ) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO student_memory("
                "tenant_id,student_id,chapter_id,kp_id,kind,memory_key,content,"
                "structured,confidence,evidence_count,source,status,last_seen_at,"
                "created_at,updated_at"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(student_id, kind, memory_key) DO UPDATE SET "
                "chapter_id=COALESCE(excluded.chapter_id, student_memory.chapter_id), "
                "kp_id=COALESCE(excluded.kp_id, student_memory.kp_id), "
                "content=excluded.content, structured=excluded.structured, "
                "confidence=MAX(student_memory.confidence, excluded.confidence), "
                "evidence_count=CASE "
                "WHEN excluded.kind=3 AND student_memory.content=excluded.content "
                "THEN student_memory.evidence_count "
                "WHEN student_memory.content=excluded.content "
                "THEN student_memory.evidence_count + excluded.evidence_count "
                "ELSE excluded.evidence_count END, "
                "source=excluded.source, "
                "status=CASE WHEN student_memory.status=1 AND excluded.source<>2 "
                "THEN student_memory.status ELSE excluded.status END, "
                "last_seen_at=excluded.last_seen_at, updated_at=excluded.updated_at",
                (
                    tenant_id,
                    student_id,
                    chapter_id,
                    kp_id,
                    int(kind),
                    memory_key,
                    content,
                    structured,
                    confidence,
                    evidence_count,
                    int(source),
                    int(status),
                    last_seen_at,
                    last_seen_at,
                    last_seen_at,
                ),
            )

    def list(
        self, student_id: int, kind: int | None = None, status: int | None = None
    ) -> list[Row]:
        sql = "SELECT * FROM student_memory WHERE student_id=? "
        params: list[Any] = [student_id]
        if kind is not None:
            sql += "AND kind=? "
            params.append(int(kind))
        if status is not None:
            sql += "AND status=? "
            params.append(int(status))
        sql += "ORDER BY last_seen_at DESC, id DESC"
        return _dicts(self.conn.execute(sql, params).fetchall())


class SqliteEventRepo:
    """event（产品事件/审计）。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def list_for_lesson(self, student_id: int, lesson_session_id: int) -> list[Row]:
        rows = self.conn.execute(
            """SELECT e.name, e.props, a.verdict AS answer_verdict
               FROM event e LEFT JOIN answer a ON a.submission_id=e.client_event_id
                 AND a.student_id=e.student_id AND a.lesson_session_id=e.lesson_session_id
               WHERE e.student_id=? AND e.lesson_session_id=? ORDER BY e.id""",
            (student_id, lesson_session_id),
        )
        return [dict(row) for row in rows]

    def log(
        self,
        *,
        tenant_id: int,
        name: int,
        student_id: int | None = None,
        lesson_session_id: int | None = None,
        client_event_id: str | None = None,
        props: str | None = None,
        source: int = 0,
        trace_id: str | None = None,
        created_at: int,
    ) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR IGNORE INTO event("
                "tenant_id,student_id,lesson_session_id,client_event_id,name,"
                "props,source,trace_id,created_at"
                ") VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    tenant_id,
                    student_id,
                    lesson_session_id,
                    client_event_id,
                    int(name),
                    props,
                    int(source),
                    trace_id,
                    created_at,
                ),
            )


class SqliteStepRepo:
    """step 级单事务提交：answer + kp_progress 重算 + event。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def _projection(self, student_id: int, kp_id: int, cycle: int) -> tuple[int, int, int, float]:
        rows = self.conn.execute(
            """SELECT a.item_version_id, a.verdict FROM answer a
               JOIN item_version v ON v.id=a.item_version_id JOIN item i ON i.id=v.item_id
               WHERE a.student_id=? AND i.knowledge_point_id=? AND a.cycle=?
                 AND a.attempt_no=1 AND a.source=0 ORDER BY a.created_at, a.id""",
            (student_id, kp_id, cycle),
        )
        return first_attempt_projection(dict(row) for row in rows)

    def claim_regrade(self, submission_id: str, now: int) -> bool:
        # Commit before calling the grader. A crash cannot trigger a second paid call.
        with self.conn:
            cursor = self.conn.execute(
                """INSERT OR IGNORE INTO answer_regrade(submission_id, original_verdict, started_at)
                   SELECT submission_id, verdict, ? FROM answer
                   WHERE submission_id=? AND source=0 AND verdict IN (2,4)""",
                (now, submission_id),
            )
            return cursor.rowcount == 1

    def finish_regrade(self, row: Row, verdict: int | None, score: float | None,
                       feedback: str, now: int) -> None:
        with self.conn:
            updated = self.conn.execute(
                """UPDATE answer_regrade SET finished_at=?, feedback=?
                   WHERE submission_id=? AND finished_at IS NULL""",
                (now, feedback, row["submission_id"]),
            )
            if not updated.rowcount:
                return
            if verdict is not None:
                changed = self.conn.execute(
                    """UPDATE answer SET verdict=?, score=? WHERE submission_id=?
                       AND source=0 AND verdict IN (2,4)""",
                    (verdict, score, row["submission_id"]),
                )
                if changed.rowcount and row["attempt_no"] == 1:
                    key = (row["student_id"], row["kp_id"], row["cycle"])
                    projection = self._projection(*key)
                    self.conn.execute(
                        """UPDATE kp_progress SET correct_n=?, wrong_n=?, evidence_n=?, level=?,
                           updated_at=?, state_version=state_version+1
                           WHERE student_id=? AND kp_id=? AND cycle=?""",
                        (*projection, now, *key),
                    )
            self.conn.execute(
                "UPDATE lesson_session SET version=version+1 WHERE id=?", (row["lesson_session_id"],)
            )

    def commit_practice_answer(
        self,
        *,
        answer: dict[str, Any],
        kp_id: int,
        event: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """单事务内写 answer、重算 kp_progress 投影并写 answer_submitted event。"""
        student_id = int(answer["student_id"])
        lesson_session_id = int(answer["lesson_session_id"])
        item_version_id = int(answer["item_version_id"])
        cycle = int(answer["cycle"])
        attempt_no = int(answer["attempt_no"])
        strategy = int(answer["strategy"])
        source = int(answer["source"])
        created_at = int(answer["created_at"])
        submission_id = str(answer["submission_id"])

        with self.conn:
            existing = None
            row = self.conn.execute(
                "SELECT * FROM answer WHERE submission_id=?",
                (submission_id,),
            ).fetchone()
            if row is None:
                # 同课次同一自然键（例如重复提交）也应按幂等处理。
                row = self.conn.execute(
                    "SELECT * FROM answer WHERE student_id=? AND lesson_session_id=? "
                    "AND item_version_id=? AND cycle=? AND attempt_no=? AND source=?",
                    (
                        student_id,
                        lesson_session_id,
                        item_version_id,
                        cycle,
                        attempt_no,
                        source,
                    ),
                ).fetchone()
            if row is not None:
                existing = row
                answer_id = int(row["id"])
            else:
                cur = self.conn.execute(
                    "INSERT INTO answer("
                    "submission_id,tenant_id,student_id,lesson_session_id,"
                    "item_version_id,cycle,attempt_no,strategy,submitted,verdict,"
                    "score,source,time_s,trace_id,created_at"
                    ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        submission_id,
                        int(answer["tenant_id"]),
                        student_id,
                        lesson_session_id,
                        item_version_id,
                        cycle,
                        attempt_no,
                        strategy,
                        str(answer["submitted"]),
                        int(answer["verdict"]),
                        answer.get("score"),
                        source,
                        float(answer.get("time_s") or 0.0),
                        answer.get("trace_id"),
                        created_at,
                    ),
                )
                answer_id = int(cur.lastrowid)

            # 从当前 cycle 的首次 practice 作答重算投影（同事务内读）。
            correct_n, wrong_n, evidence_n, level = self._projection(student_id, kp_id, cycle)
            kp = self.conn.execute(
                "SELECT chapter_id FROM knowledge_point WHERE id=?",
                (kp_id,),
            ).fetchone()
            if kp is None:
                raise ValueError(f"knowledge_point 不存在：{kp_id}")
            chapter_id = int(kp["chapter_id"])
            item_row = self.conn.execute(
                "SELECT item_id FROM item_version WHERE id=?",
                (item_version_id,),
            ).fetchone()
            current_item_id = int(item_row["item_id"]) if item_row is not None else None
            progress = self.conn.execute(
                "SELECT state_version FROM kp_progress WHERE student_id=? AND kp_id=?",
                (student_id, kp_id),
            ).fetchone()
            if progress is None:
                self.conn.execute(
                    "INSERT INTO kp_progress("
                    "tenant_id,student_id,chapter_id,kp_id,status,cycle,strategy,"
                    "current_item_id,phase,attempts,replans,correct_n,wrong_n,"
                    "evidence_n,level,state_version,updated_at"
                    ") VALUES (?,?,?,?,?,?,?,?,0,0,0,?,?,?,?,1,?)",
                    (
                        int(answer["tenant_id"]),
                        student_id,
                        chapter_id,
                        kp_id,
                        int(KPStatus.PENDING),
                        cycle,
                        strategy,
                        current_item_id,
                        correct_n,
                        wrong_n,
                        evidence_n,
                        level,
                        created_at,
                    ),
                )
            else:
                self.conn.execute(
                    "UPDATE kp_progress SET cycle=?, strategy=?, current_item_id=?, "
                    "correct_n=?, wrong_n=?, evidence_n=?, level=?, "
                    "state_version=state_version+1, updated_at=? "
                    "WHERE student_id=? AND kp_id=?",
                    (
                        cycle,
                        strategy,
                        current_item_id,
                        correct_n,
                        wrong_n,
                        evidence_n,
                        level,
                        created_at,
                        student_id,
                        kp_id,
                    ),
                )

            if event is not None:
                self.conn.execute(
                    "INSERT OR IGNORE INTO event("
                    "tenant_id,student_id,lesson_session_id,client_event_id,name,"
                    "props,source,trace_id,created_at"
                    ") VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        int(event["tenant_id"]),
                        int(event["student_id"]),
                        int(event["lesson_session_id"]),
                        event.get("client_event_id"),
                        int(event["name"]),
                        event.get("props"),
                        int(event.get("source", 2)),
                        event.get("trace_id"),
                        int(event["created_at"]),
                    ),
                )

        return {
            "answer_id": answer_id,
            "new_answer": existing is None,
            "stored": _dict(existing) if existing is not None else None,
            "correct_n": correct_n,
            "wrong_n": wrong_n,
            "evidence_n": evidence_n,
            "level": level,
        }


class SqliteBffRepo:
    """API/BFF 适配层持久化（课次事务、幂等记录、turn 日志、事件序号）。"""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    # ------------------------------------------------------------ 基础读取
    def get_student(self, student_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM app_user WHERE id=?", (student_id,)
        ).fetchone()
        return _dict(row)

    def get_chapter(self, chapter_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT c.*, s.code AS subject_code FROM chapter c "
            "JOIN subject s ON s.id=c.subject_id WHERE c.id=?", (chapter_id,)
        ).fetchone()
        return _dict(row)

    def get_chapter_by_code(self, code: str) -> Row | None:
        row = self.conn.execute(
            "SELECT c.*, s.code AS subject_code FROM chapter c "
            "JOIN subject s ON s.id=c.subject_id WHERE c.code=?", (code,)
        ).fetchone()
        return _dict(row)

    def teachable_chapters(self, student_id: int) -> list[Row]:
        rows = self.conn.execute(
            """SELECT c.id, c.code, c.title, s.name AS subject,
                      p.status AS progress_status, l.id AS active_session
               FROM chapter c JOIN subject s ON s.id=c.subject_id
               LEFT JOIN v_chapter_progress p ON p.chapter_id=c.id AND p.student_id=?
               LEFT JOIN lesson_session l ON l.chapter_id=c.id AND l.student_id=? AND l.status=1
               WHERE c.status=1 AND s.status=0 AND EXISTS (
                   SELECT 1 FROM knowledge_point kp WHERE kp.chapter_id=c.id AND kp.is_teachable=1
               )
               ORDER BY s.id, c.ordinal, c.id""",
            (student_id, student_id),
        ).fetchall()
        return _dicts(rows)

    def list_chapters(self) -> list[Row]:
        rows = self.conn.execute("SELECT * FROM chapter ORDER BY ordinal, id").fetchall()
        return _dicts(rows)

    def list_teachable_kps(self, chapter_id: int) -> list[Row]:
        rows = self.conn.execute(
            "SELECT * FROM knowledge_point WHERE chapter_id=? AND is_teachable=1 "
            "ORDER BY ordinal, id",
            (chapter_id,),
        ).fetchall()
        return _dicts(rows)

    def get_product(self, code: str) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM lesson_product WHERE code=?", (code,)
        ).fetchone()
        return _dict(row)

    def balance(self, student_id: int) -> int:
        row = self.conn.execute(
            "SELECT COALESCE(SUM(delta), 0) AS balance FROM credit_txn WHERE student_id=?",
            (student_id,),
        ).fetchone()
        return int(row["balance"] if row is not None else 0)

    def practice_targets(self, chapter_id: int) -> set[int]:
        """Only disclose the existence of source exercises, never draft content."""
        return {row[0] for row in self.conn.execute(
            "SELECT DISTINCT kp.id FROM knowledge_point kp JOIN item i ON i.knowledge_point_id=kp.id "
            "WHERE kp.chapter_id=? AND i.purpose=1", (chapter_id,)
        )}

    def correct_evidence(self, student_id: int, chapter_id: int, *, lesson_id: int | None = None) -> dict[int, dict[str, int]]:
        """Count correct practices by assistance. Never infer support for legacy answers."""
        rows = self.conn.execute(
            """SELECT i.knowledge_point_id, a.attempt_no, a.cycle, e.props,
                      EXISTS (SELECT 1 FROM answer prior
                              WHERE prior.student_id=a.student_id AND prior.item_version_id=a.item_version_id
                                AND prior.source IN (0, 2) AND prior.id<a.id)
               FROM answer a JOIN item_version v ON a.item_version_id=v.id
               JOIN item i ON v.item_id=i.id JOIN knowledge_point kp ON kp.id=i.knowledge_point_id
               LEFT JOIN event e ON e.client_event_id=a.submission_id AND e.student_id=a.student_id
                 AND e.name=? AND e.lesson_session_id=a.lesson_session_id
               WHERE a.student_id=? AND kp.chapter_id=? AND a.source=0 AND a.verdict=1
                 AND i.status=0 AND i.purpose=1 AND kp.assessment_mode=0
                 AND (? IS NULL OR a.lesson_session_id=?)""",
            (int(EventName.ANSWER_SUBMITTED), student_id, chapter_id, lesson_id, lesson_id),
        )
        totals: dict[int, dict[str, int]] = {}
        for kp, attempt, cycle, props, prior in rows:
            try:
                data = json.loads(props or "{}")
            except ValueError:
                data = {}
            if not isinstance(data, dict):
                data = {}
            # Older events stored the classification but no explicit question flag.
            recorded = data.get("support")
            asked = data.get("asked")
            if asked is not True:
                asked = True if recorded == "question" else False if recorded == "independent" else None
            kind = practice_support(
                attempt, cycle, data.get("hint_level"), asked=asked, previously_answered=bool(prior)
            )
            counts = totals.setdefault(kp, {})
            counts[kind] = counts.get(kind, 0) + 1
        return totals

    def list_kp_progress(self, student_id: int, chapter_id: int) -> list[Row]:
        rows = self.conn.execute(
            "SELECT p.*, kp.ordinal AS kp_ordinal, kp.title AS kp_title, "
            "kp.threshold AS kp_threshold, kp.assessment_mode AS kp_assessment_mode "
            "FROM kp_progress p JOIN knowledge_point kp ON kp.id = p.kp_id "
            "WHERE p.student_id=? AND p.chapter_id=? AND kp.is_teachable=1 "
            "ORDER BY kp.ordinal, kp.id",
            (student_id, chapter_id),
        ).fetchall()
        return _dicts(rows)

    # ------------------------------------------------------------ 幂等记录
    def get_idempotency(self, lesson_session_id: int, action_id: str) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM turn_idempotency WHERE lesson_session_id=? AND action_id=?",
            (lesson_session_id, action_id),
        ).fetchone()
        return _dict(row)

    def get_running_turn(self, lesson_session_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM turn_idempotency WHERE lesson_session_id=? AND status=0 "
            "ORDER BY id DESC LIMIT 1",
            (lesson_session_id,),
        ).fetchone()
        return _dict(row)

    def get_latest_completed(self, lesson_session_id: int) -> Row | None:
        row = self.conn.execute(
            "SELECT * FROM turn_idempotency WHERE lesson_session_id=? AND status=1 "
            "ORDER BY updated_at DESC, id DESC LIMIT 1",
            (lesson_session_id,),
        ).fetchone()
        return _dict(row)

    def insert_idempotency_running(
        self,
        *,
        tenant_id: int,
        lesson_session_id: int,
        action_id: str,
        turn_id: str,
        action_payload: str,
        now_ms: int,
    ) -> Row:
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO turn_idempotency("
                "tenant_id,lesson_session_id,action_id,turn_id,action_payload,"
                "status,final_version,result_snapshot,created_at,updated_at"
                ") VALUES (?,?,?,?,?,?,NULL,NULL,?,?)",
                (
                    tenant_id,
                    lesson_session_id,
                    action_id,
                    turn_id,
                    action_payload,
                    0,
                    now_ms,
                    now_ms,
                ),
            )
            row_id = int(cur.lastrowid)
        return self.get_idempotency(lesson_session_id, action_id) or {"id": row_id}

    def set_idempotency_running(
        self, row_id: int, *, action_payload: str, now_ms: int
    ) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE turn_idempotency SET status=0, action_payload=?, "
                "final_version=NULL, result_snapshot=NULL, updated_at=? WHERE id=?",
                (action_payload, now_ms, row_id),
            )

    def mark_idempotency_completed(
        self,
        row_id: int,
        *,
        final_version: int,
        result_snapshot: str,
        now_ms: int,
    ) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE turn_idempotency SET status=1, final_version=?, "
                "result_snapshot=?, updated_at=? WHERE id=?",
                (final_version, result_snapshot, now_ms, row_id),
            )

    def mark_idempotency_failed(self, row_id: int, *, now_ms: int) -> None:
        with self.conn:
            self.conn.execute(
                "UPDATE turn_idempotency SET status=2, final_version=NULL, "
                "result_snapshot=NULL, updated_at=? WHERE id=?",
                (now_ms, row_id),
            )

    # ------------------------------------------------------------ turn 日志
    def list_turn_log(self, lesson_session_id: int) -> list[Row]:
        rows = self.conn.execute(
            "SELECT * FROM turn_log WHERE lesson_session_id=? ORDER BY seq, id",
            (lesson_session_id,),
        ).fetchall()
        return _dicts(rows)

    def allocate_event_seq(self, lesson_session_id: int) -> int:
        """原子分配 lesson 级单调 SSE 事件序号（lesson_session.last_seq）。"""
        with self.conn:
            row = self.conn.execute(
                "UPDATE lesson_session SET last_seq = last_seq + 1 "
                "WHERE id=? RETURNING last_seq",
                (lesson_session_id,),
            ).fetchone()
        if row is None:
            raise ValueError(f"lesson_session 不存在：{lesson_session_id}")
        return int(row["last_seq"])

    def commit_turn_success(
        self,
        *,
        tenant_id: int,
        lesson_session_id: int,
        action_id: str,
        turn_id: str,
        expected_version: int,
        new_version: int,
        entries: list[dict[str, Any]],
        prompt_snapshot: dict[str, Any] | None,
        snapshot_json: str,
        now_ms: int,
    ) -> None:
        """单事务：版本 +1、追加 turn_log、幂等记录 completed。"""
        conn = self.conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT version FROM lesson_session WHERE id=?",
                (lesson_session_id,),
            ).fetchone()
            if row is None:
                raise RuntimeError(f"lesson_session 不存在：{lesson_session_id}")
            current_version = int(row["version"])
            if current_version != int(expected_version):
                raise RuntimeError(
                    f"version 已变化：expected={expected_version} current={current_version}"
                )
            if int(new_version) != current_version + 1:
                raise RuntimeError("new_version 必须等于 current_version + 1")
            seq_row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM turn_log "
                "WHERE lesson_session_id=?",
                (lesson_session_id,),
            ).fetchone()
            next_seq = int(seq_row["max_seq"] if seq_row is not None else 0) + 1
            all_entries = list(entries)
            if prompt_snapshot is not None:
                all_entries.append(prompt_snapshot)
            for entry in all_entries:
                kind = int(entry["kind"])
                entry_id = entry.get("entry_id") if kind != 6 else None
                prompt_id = entry.get("prompt_id") if kind == 6 else None
                if kind == 6:
                    prompt_id = prompt_id or entry["payload"].get("prompt_id")
                payload = entry["payload"]
                payload_text = (
                    payload
                    if isinstance(payload, str)
                    else json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
                )
                conn.execute(
                    "INSERT INTO turn_log("
                    "tenant_id,lesson_session_id,turn_id,seq,entry_id,prompt_id,"
                    "kind,payload,at_ms,created_at"
                    ") VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        tenant_id,
                        lesson_session_id,
                        turn_id,
                        next_seq,
                        entry_id,
                        prompt_id,
                        kind,
                        payload_text,
                        int(entry.get("at_ms") or now_ms),
                        now_ms,
                    ),
                )
                next_seq += 1
            conn.execute(
                "UPDATE lesson_session SET version=?, updated_at=? WHERE id=?",
                (int(new_version), now_ms, lesson_session_id),
            )
            conn.execute(
                "UPDATE turn_idempotency SET status=1, final_version=?, "
                "result_snapshot=?, updated_at=? "
                "WHERE lesson_session_id=? AND action_id=?",
                (int(new_version), snapshot_json, now_ms, lesson_session_id, action_id),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    # ------------------------------------------------------------ 开课事务
    def lesson_eligibility(
        self, student_id: int, chapter_id: int, *, ignore_session_id: int | None = None
    ) -> Row:
        active = self.conn.execute(
            "SELECT 1 FROM lesson_session WHERE student_id=? AND chapter_id=? "
            "AND status=1 AND id IS NOT ?",
            (student_id, chapter_id, ignore_session_id),
        ).fetchone()
        if active:
            return {"kind": "resume", "targets": []}
        kind, targets = self._new_lesson_targets(student_id, chapter_id)
        return {"kind": kind, "targets": [row["title"] for row in targets]}

    def _new_lesson_targets(
        self, student_id: int, chapter_id: int
    ) -> tuple[str, list[sqlite3.Row]]:
        rows = self.conn.execute(
            """SELECT k.*, COALESCE(p.status, 0) AS progress_status, p.cycle
               FROM knowledge_point k
               JOIN chapter c ON c.id=k.chapter_id AND c.status=1
               JOIN subject s ON s.id=c.subject_id AND s.status=0
               LEFT JOIN kp_progress p ON p.kp_id=k.id AND p.student_id=?
               WHERE k.chapter_id=? AND k.is_teachable=1 ORDER BY k.ordinal,k.id""",
            (student_id, chapter_id),
        ).fetchall()
        required = [r for r in rows if r["is_required"]]
        if required and all(r["progress_status"] == KPStatus.PASSED for r in required):
            return "completed", []
        if any(r["progress_status"] in (KPStatus.PENDING, KPStatus.CURRENT) for r in rows):
            return "normal", []

        items = SqliteItemRepo(self.conn)
        targets = []
        for row in rows:
            if row["progress_status"] != KPStatus.ABANDONED or row["assessment_mode"] != 0:
                continue
            practice = items.approved_for_kp(row["id"], purpose=1)
            count = sum(item["gradeable"] > 0 for item in practice)
            if count >= row["min_evidence"] and (1 + count) / (2 + count) >= row["threshold"]:
                targets.append(row)
        return ("remedial", targets) if targets else ("unavailable", [])

    def _restart_target(self, student_id: int, target: sqlite3.Row, now_ms: int) -> None:
        last_cycle = self.conn.execute(
            """SELECT MAX(a.cycle) FROM answer a
               JOIN item_version v ON v.id=a.item_version_id
               JOIN item i ON i.id=v.item_id
               WHERE a.student_id=? AND i.knowledge_point_id=?""",
            (student_id, target["id"]),
        ).fetchone()[0]
        cycle = next_round(max(target["cycle"], last_cycle or 0))
        self.conn.execute(
            """UPDATE kp_progress SET status=0, cycle=?, strategy=0, current_item_id=NULL,
               phase=0, attempts=0, replans=0, correct_n=0, wrong_n=0, evidence_n=0,
               level=0, state_version=state_version+1, updated_at=?
               WHERE student_id=? AND kp_id=? AND status=3""",
            (cycle, now_ms, student_id, target["id"]),
        )

    def open_lesson_atomic(
        self,
        *,
        student_id: int,
        chapter_id: int,
        product_code: str,
        now_ms: int,
        remedial: bool = False,
        plan_version_id: int | None = None,
        plan_limited: bool = False,
    ) -> tuple[str, Row | None]:
        """BEGIN IMMEDIATE 内检查 active/余额并建课次+扣费+事件+seed 进度。

        返回 (outcome, session_row)：
        - "created"：新建成功
        - "active"：已有 active，未扣费
        - "insufficient_credit" / "chapter_not_available" / "product_missing"
        """
        conn = self.conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            student = conn.execute(
                "SELECT * FROM app_user WHERE id=?", (student_id,)
            ).fetchone()
            if student is None:
                conn.rollback()
                return "student_not_found", None
            tenant_id = int(student["tenant_id"])

            active = conn.execute(
                "SELECT * FROM lesson_session WHERE student_id=? AND chapter_id=? "
                "AND status=1 ORDER BY id DESC LIMIT 1",
                (student_id, chapter_id),
            ).fetchone()
            if active is not None:
                conn.commit()
                return "active", dict(active)

            kind, targets = self._new_lesson_targets(student_id, chapter_id)
            if kind != ("remedial" if remedial else "normal"):
                conn.rollback()
                return "chapter_not_available", None

            product = conn.execute(
                "SELECT * FROM lesson_product WHERE code=? AND status=0", (product_code,)
            ).fetchone()
            if product is None:
                conn.rollback()
                return "product_missing", None
            cost = int(product["credit_cost"])
            duration_s = int(product["duration_s"])
            balance_row = conn.execute(
                "SELECT COALESCE(SUM(delta), 0) AS balance FROM credit_txn WHERE student_id=?",
                (student_id,),
            ).fetchone()
            balance = int(balance_row["balance"] if balance_row is not None else 0)
            if balance < cost:
                conn.rollback()
                return "insufficient_credit", None

            kps = conn.execute(
                "SELECT * FROM knowledge_point WHERE chapter_id=? AND is_teachable=1 "
                "ORDER BY ordinal, id",
                (chapter_id,),
            ).fetchall()
            if not kps:
                conn.rollback()
                return "chapter_not_available", None

            session_cols = {
                row[1] for row in conn.execute("PRAGMA table_info(lesson_session)")
            }
            has_plan = "plan_version_id" in session_cols
            if has_plan:
                limited_col = "plan_limited" in session_cols
                extra_cols = ",plan_version_id" + (",plan_limited" if limited_col else "")
                extra_marks = ",?" + (",?" if limited_col else "")
                extra_values: list[Any] = [plan_version_id]
                if limited_col:
                    extra_values.append(int(bool(plan_limited)))
                cur = conn.execute(
                    "INSERT INTO lesson_session("
                    "tenant_id,student_id,product_id,chapter_id,status,started_at,"
                    "ends_at,time_budget_s,remaining_s,credits_charged,created_at,"
                    "updated_at,version,last_seq" + extra_cols +
                    ") VALUES (?,?,?,?,1,?,?,?,?,?,?,?,1,0" + extra_marks + ")",
                    (
                        tenant_id,
                        student_id,
                        int(product["id"]),
                        chapter_id,
                        now_ms,
                        now_ms + duration_s * 1000,
                        duration_s,
                        duration_s,
                        cost,
                        now_ms,
                        now_ms,
                        *extra_values,
                    ),
                )
            else:
                cur = conn.execute(
                    "INSERT INTO lesson_session("
                    "tenant_id,student_id,product_id,chapter_id,status,started_at,"
                    "ends_at,time_budget_s,remaining_s,credits_charged,created_at,"
                    "updated_at,version,last_seq"
                    ") VALUES (?,?,?,?,1,?,?,?,?,?,?,?,1,0)",
                    (
                        tenant_id,
                        student_id,
                        int(product["id"]),
                        chapter_id,
                        now_ms,
                        now_ms + duration_s * 1000,
                        duration_s,
                        duration_s,
                        cost,
                        now_ms,
                        now_ms,
                    ),
                )
            session_id = int(cur.lastrowid)

            conn.execute(
                "INSERT INTO credit_txn("
                "tenant_id,student_id,delta,reason,amount_cents,currency,method,"
                "payment_ref,refund_of_txn_id,lesson_session_id,created_by,note,created_at"
                ") VALUES (?,?,?,?,?,?,NULL,NULL,NULL,?,NULL,?,?)",
                (
                    tenant_id,
                    student_id,
                    -cost,
                    2,  # lesson_use
                    0,
                    product["currency"],
                    session_id,
                    f"lesson_session:{session_id}",
                    now_ms,
                ),
            )

            event_rows = [
                (
                    tenant_id,
                    student_id,
                    session_id,
                    f"lesson_started:{session_id}",
                    4,  # EventName.LESSON_STARTED
                    json.dumps(
                        {
                            "lesson_session_id": session_id,
                            "chapter_id": chapter_id,
                            "product": product_code,
                            "remedial": remedial,
                            "target_kp_ids": [row["id"] for row in targets],
                        },
                        ensure_ascii=False,
                    ),
                    2,
                    now_ms,
                ),
                (
                    tenant_id,
                    student_id,
                    session_id,
                    f"credit_used:{session_id}",
                    3,  # EventName.CREDIT_USED
                    json.dumps(
                        {
                            "lesson_session_id": session_id,
                            "delta": -cost,
                            "reason": 2,
                            "balance_after": balance - cost,
                        },
                        ensure_ascii=False,
                    ),
                    2,
                    now_ms,
                ),
            ]
            for event in event_rows:
                conn.execute(
                    "INSERT OR IGNORE INTO event("
                    "tenant_id,student_id,lesson_session_id,client_event_id,name,"
                    "props,source,trace_id,created_at"
                    ") VALUES (?,?,?,?,?,?,?,NULL,?)",
                    event,
                )

            for target in targets:
                self._restart_target(student_id, target, now_ms)

            # seed kp_progress：为所有可教学 KP 建 pending；确保首个可用 KP 置 current。
            for kp in kps:
                conn.execute(
                    "INSERT OR IGNORE INTO kp_progress("
                    "tenant_id,student_id,chapter_id,kp_id,status,updated_at"
                    ") VALUES (?,?,?,?,0,?)",
                    (tenant_id, student_id, chapter_id, int(kp["id"]), now_ms),
                )
            current = conn.execute(
                "SELECT kp_id FROM kp_progress WHERE student_id=? AND chapter_id=? "
                "AND status=1 LIMIT 1",
                (student_id, chapter_id),
            ).fetchone()
            if current is None:
                pending = conn.execute(
                    "SELECT p.kp_id FROM kp_progress p "
                    "JOIN knowledge_point kp ON kp.id = p.kp_id "
                    "WHERE p.student_id=? AND p.chapter_id=? AND kp.is_teachable=1 "
                    "AND p.status=0 ORDER BY kp.ordinal, kp.id LIMIT 1",
                    (student_id, chapter_id),
                ).fetchone()
                if pending is None:
                    conn.rollback()
                    return "chapter_not_available", None
                conn.execute(
                    "UPDATE kp_progress SET status=1, updated_at=?, "
                    "state_version=state_version+1 WHERE student_id=? AND kp_id=?",
                    (now_ms, student_id, int(pending["kp_id"])),
                )

            conn.commit()
            session = conn.execute(
                "SELECT * FROM lesson_session WHERE id=?", (session_id,)
            ).fetchone()
            return "created", dict(session) if session is not None else None
        except sqlite3.IntegrityError:
            conn.rollback()
            active = self.conn.execute(
                "SELECT * FROM lesson_session WHERE student_id=? AND chapter_id=? "
                "AND status=1 ORDER BY id DESC LIMIT 1",
                (student_id, chapter_id),
            ).fetchone()
            if active is not None:
                return "active", dict(active)
            raise
        except Exception:
            conn.rollback()
            raise


class SqliteStore:
    """持有 SQLite 连接与 repository 的容器。"""

    def __init__(self, db_path: str | Path = "data/ch23.sqlite") -> None:
        path = Path(db_path)
        if str(db_path) != ":memory:" and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA busy_timeout = 10000")
        self.sessions = SqliteSessionRepo(self.conn)
        self.progress = SqliteProgressRepo(self.conn)
        self.items = SqliteItemRepo(self.conn)
        self.content = SqliteContentRepo(self.conn)
        self.answers = SqliteAnswerRepo(self.conn)
        self.memory = SqliteMemoryRepo(self.conn)
        self.events = SqliteEventRepo(self.conn)
        self.steps = SqliteStepRepo(self.conn)
        self.bff = SqliteBffRepo(self.conn)
        self.plans = SqlitePlanRepo(self.conn)
        self.repos = Repos(
            sessions=self.sessions,
            progress=self.progress,
            items=self.items,
            content=self.content,
            answers=self.answers,
            memory=self.memory,
            events=self.events,
            steps=self.steps,
            bff=self.bff,
            plans=self.plans,
        )

    def commit_step(
        self,
        *,
        answer: dict[str, Any],
        kp_id: int,
        event: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """兼容入口：内容与 repos.steps.commit_practice_answer 相同。"""
        return self.steps.commit_practice_answer(
            answer=answer, kp_id=kp_id, event=event
        )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "SqliteStore":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


def open_store(db_path: str | Path = "data/ch23.sqlite") -> SqliteStore:
    return SqliteStore(db_path)
