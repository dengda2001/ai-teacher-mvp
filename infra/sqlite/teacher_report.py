"""Read one authorized teacher's report from one read-only SQLite snapshot."""
from __future__ import annotations

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path


@contextmanager
def report_reader(db_path: str, teacher_id: int, student_ids: tuple[int, ...]):
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        actor = db.execute(
            """SELECT u.tenant_id FROM app_user u JOIN tenant t ON t.id=u.tenant_id
               WHERE u.id=? AND u.role=1 AND u.status=0 AND t.status=0""", (teacher_id,)
        ).fetchone()
        if not actor:
            yield None
            return
        yield ReportReader(db, actor["tenant_id"], student_ids)


class ReportReader:
    def __init__(self, db, tenant_id, student_ids):
        self.db = db
        self.tenant_id = tenant_id
        slots = ",".join("?" for _ in student_ids)
        self.students = {
            str(row["id"]): row["display_name"] or f"学生 {row['id']}"
            for row in db.execute(
                f"""SELECT id, display_name FROM app_user WHERE tenant_id=? AND role=0 AND status=0
                    AND id IN ({slots}) ORDER BY id""", (tenant_id, *student_ids)
            )
        }
        self.chapters = {
            row["code"]: dict(row)
            for row in db.execute(
                """SELECT c.id,c.code,c.title,s.name AS subject FROM chapter c
                   JOIN subject s ON s.id=c.subject_id WHERE s.status=0 AND c.status=1
                   ORDER BY s.id,c.ordinal"""
            )
        }

    def evidence(self, student_id: str, chapter_code: str):
        if student_id not in self.students or chapter_code not in self.chapters:
            raise PermissionError
        chapter_id = self.chapters[chapter_code]["id"]
        scope = self.tenant_id, int(student_id), chapter_id
        points = self.db.execute(
            """SELECT id,title,assessment_mode FROM knowledge_point
               WHERE chapter_id=? AND is_teachable=1 ORDER BY ordinal""", (chapter_id,)
        )
        answers = self.db.execute(
            """SELECT a.id,a.submission_id,a.lesson_session_id,a.item_version_id,a.attempt_no,
                      a.cycle,a.source,a.submitted,a.verdict,a.created_at,v.stem,v.answer_type,v.answer_spec,i.knowledge_point_id,
                      e.props,r.started_at,r.finished_at
               FROM lesson_session l JOIN answer a ON a.lesson_session_id=l.id
                 AND a.tenant_id=l.tenant_id AND a.student_id=l.student_id
               JOIN item_version v ON v.id=a.item_version_id
               JOIN item i ON i.id=v.item_id AND i.purpose=1
               JOIN knowledge_point k ON k.id=i.knowledge_point_id AND k.chapter_id=l.chapter_id
               LEFT JOIN event e ON e.client_event_id=a.submission_id AND e.name=7
                 AND e.tenant_id=l.tenant_id AND e.student_id=l.student_id AND e.lesson_session_id=l.id
               LEFT JOIN answer_regrade r ON r.submission_id=a.submission_id
               WHERE l.tenant_id=? AND l.student_id=? AND l.chapter_id=? AND a.source IN (0,2)
               ORDER BY a.created_at,a.id""", scope
        )
        logs = self.db.execute(
            """SELECT t.lesson_session_id,t.kind,t.payload FROM turn_log t
               JOIN lesson_session l ON l.id=t.lesson_session_id AND l.tenant_id=t.tenant_id
               WHERE l.tenant_id=? AND l.student_id=? AND l.chapter_id=? AND t.kind BETWEEN 0 AND 4
               ORDER BY t.lesson_session_id,t.seq""", scope
        )
        return points, answers, logs
