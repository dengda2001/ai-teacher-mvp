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

from domain.enums import KPStatus, LessonStatus, Verdict
from domain.repositories import Repos, Row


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
    ) -> int:
        now = _now_ms()
        with self.conn:
            cur = self.conn.execute(
                "INSERT INTO lesson_session("
                "tenant_id,student_id,product_id,chapter_id,status,started_at,ends_at,"
                "time_budget_s,remaining_s,credits_charged,created_at,updated_at"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    tenant_id,
                    student_id,
                    product_id,
                    chapter_id,
                    int(LessonStatus.ACTIVE),
                    started_at,
                    ends_at,
                    time_budget_s,
                    time_budget_s,
                    credits_charged,
                    now,
                    now,
                ),
            )
            return int(cur.lastrowid)

    def update(self, lesson_session_id: int, **fields: Any) -> None:
        allowed = {
            "status", "started_at", "ends_at", "remaining_s",
            "credits_charged", "ended_reason", "version", "last_seq",
            "updated_at",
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
            "SELECT p.* FROM kp_progress p "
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

    def load_pack(self, student_id: int, kp_id: int | None, limit: int = 10) -> list[Row]:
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
        summary_limit = min(limit, 2 if kp_id is not None else 5)
        add(
            _dicts(
                self.conn.execute(
                    "SELECT * FROM student_memory WHERE student_id=? "
                    "AND kind=3 AND status NOT IN (2, 3) "
                    "ORDER BY last_seen_at DESC, id DESC LIMIT ?",
                    (student_id, summary_limit),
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
            rows = self.conn.execute(
                "SELECT a.verdict FROM answer a "
                "JOIN item_version iv ON iv.id = a.item_version_id "
                "JOIN item i ON i.id = iv.item_id "
                "WHERE a.student_id=? AND i.knowledge_point_id=? "
                "AND a.cycle=? AND a.attempt_no=1 AND a.source=0",
                (student_id, kp_id, cycle),
            ).fetchall()
            correct_n = sum(1 for r in rows if int(r["verdict"]) == int(Verdict.CORRECT))
            wrong_n = sum(
                1
                for r in rows
                if int(r["verdict"]) in (int(Verdict.INCORRECT), int(Verdict.PARTIAL))
            )
            evidence_n = correct_n + wrong_n
            level = (
                (1 + correct_n) / (2 + correct_n + wrong_n)
                if evidence_n > 0
                else 0.0
            )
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
            "correct_n": correct_n,
            "wrong_n": wrong_n,
            "evidence_n": evidence_n,
            "level": level,
        }


class SqliteStore:
    """持有 SQLite 连接与 7 个 repository 的容器。"""

    def __init__(self, db_path: str | Path = "data/ch23.sqlite") -> None:
        path = Path(db_path)
        if str(db_path) != ":memory:" and not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = str(db_path)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.sessions = SqliteSessionRepo(self.conn)
        self.progress = SqliteProgressRepo(self.conn)
        self.items = SqliteItemRepo(self.conn)
        self.content = SqliteContentRepo(self.conn)
        self.answers = SqliteAnswerRepo(self.conn)
        self.memory = SqliteMemoryRepo(self.conn)
        self.events = SqliteEventRepo(self.conn)
        self.steps = SqliteStepRepo(self.conn)
        self.repos = Repos(
            sessions=self.sessions,
            progress=self.progress,
            items=self.items,
            content=self.content,
            answers=self.answers,
            memory=self.memory,
            events=self.events,
            steps=self.steps,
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
