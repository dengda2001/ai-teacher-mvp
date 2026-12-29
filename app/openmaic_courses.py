"""MAIC-13. One trusted roster and pinned release per teacher, one DB per tenant."""
import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.openmaic_new_book import NewBook, _preview
from app.openmaic_questions import Questions


@dataclass(frozen=True)
class Actor:
    tenant: str
    role: str
    id: str


class Courses:
    @classmethod
    def from_config(cls, path):
        config = json.loads(Path(path).read_text())
        db = Path(config.pop("db"))
        if not db.is_file():
            raise ValueError("release_required")
        return cls(Questions(NewBook(db), config["teacher"]), **config)

    def __init__(self, repo, *, tenant, teacher, students, courses, revision, evidence):
        self.repo = repo
        self.teacher = Actor(tenant, "teacher", teacher)
        self.students = dict(students)
        self.revision = revision
        if (teacher != repo.teacher_id or not tenant or not students or not courses
                or not isinstance(evidence, str) or not evidence.strip()):
            raise ValueError("activation_blocked")
        self.scope = tenant, teacher
        with closing(sqlite3.connect(repo.book.db)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS course_owner(singleton INTEGER PRIMARY KEY CHECK(singleton=1), tenant TEXT);
                CREATE TABLE IF NOT EXISTS assignments(
                    tenant TEXT, teacher TEXT, student TEXT, course TEXT, revision TEXT, chapter TEXT, kp TEXT,
                    active INTEGER, completed INTEGER DEFAULT 0,
                    PRIMARY KEY(tenant,teacher,student,course,revision,chapter,kp));
                CREATE TABLE IF NOT EXISTS course_enrollment(
                    tenant TEXT, teacher TEXT, student TEXT, course TEXT, revision TEXT, chapter TEXT, kp TEXT,
                    lesson TEXT, plan INTEGER, runtime INTEGER, start_version INTEGER, bff_kp TEXT,
                    PRIMARY KEY(tenant,teacher,student,course,revision,chapter,kp,lesson));
                CREATE TABLE IF NOT EXISTS course_audit(
                    tenant TEXT, teacher TEXT, actor TEXT, role TEXT, action TEXT, student TEXT,
                    revision TEXT, detail TEXT, result TEXT, time TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
            """)
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT OR IGNORE INTO course_owner VALUES(1,?)", (tenant,))
            if db.execute("SELECT tenant FROM course_owner").fetchone()[0] != tenant:
                raise PermissionError("tenant_mismatch")
            release = self._live()
            self.catalog = {}
            for course in courses:
                cid = course["id"]
                lessons = [dict(chapter=l["path"], kp=l["target"], title=l["plans"][0]["title"])
                           for l in release["lessons"] if l["path"] in course["chapters"]]
                paths = {l["chapter"] for l in lessons}
                if (not cid or cid in self.catalog or not paths or paths != set(course["chapters"])
                        or any(map(_preview, paths))):
                    raise ValueError("invalid_course")
                self.catalog[cid] = dict(id=cid, title=course["title"], subject=course["subject"],
                                         revision=revision, lessons=lessons)
            self.keys = {(cid, revision, l["chapter"], l["kp"])
                         for cid, c in self.catalog.items() for l in c["lessons"]}
            self.native = {}
            for course in courses:
                for mapping in course.get("native", []):
                    chapter_id = mapping["chapter_id"]
                    item = dict(course=course["id"], revision=revision, chapter=mapping["chapter"], kp=mapping["kp"])
                    self._key(item)
                    if (not isinstance(chapter_id, str) or not chapter_id or chapter_id in self.native
                            or type(mapping["revision"]) is not int):
                        raise ValueError("invalid_native_mapping")
                    lesson = next(l for l in release["lessons"] if l["path"] == item["chapter"]
                                  and l["target"] == item["kp"])
                    self.native[chapter_id] = (item, mapping["revision"], lesson["source_revision"])
            self._audit(db, self.teacher, "activate", "", dict(evidence=evidence, courses=courses), "ok")

    def _live(self):
        release = self.repo.live()
        if release["revision"] != self.revision:
            raise ValueError("stale_revision")
        return release

    def _audit(self, db, actor, action, student, detail, result):
        db.execute("""INSERT INTO course_audit(tenant,teacher,actor,role,action,student,revision,detail,result)
                      VALUES(?,?,?,?,?,?,?,?,?)""",
                   (*self.scope, actor.id, actor.role, action, student if isinstance(student, str) else "",
                    self.revision, json.dumps(detail, ensure_ascii=False), result))

    def reject_anonymous(self, action):
        with closing(sqlite3.connect(self.repo.book.db)) as db, db:
            self._audit(db, Actor("", "anonymous", ""), action, "", None, "unauthorized")

    @contextmanager
    def _access(self, actor, action, student="", selections=None):
        with closing(sqlite3.connect(self.repo.book.db)) as db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            db.execute("SAVEPOINT operation")
            try:
                if action in ("dashboard", "assign", "revoke"):
                    if actor != self.teacher:
                        raise PermissionError("teacher_required")
                elif actor != Actor(self.teacher.tenant, "student", student):
                    raise PermissionError("student_required")
                if action != "dashboard" and (not isinstance(student, str) or student not in self.students):
                    raise PermissionError("unknown_student")
                release = self._live()
                yield db, release
                if selections is not None:
                    self._audit(db, actor, action, student, selections, "ok")
            except Exception as exc:
                db.execute("ROLLBACK TO operation")
                result = str(exc) if isinstance(exc, (ValueError, PermissionError)) else "operation_failed"
                self._audit(db, actor, action, student, selections, result)
                db.commit()
                raise
            db.commit()

    def _key(self, item):
        fields = ("course", "revision", "chapter", "kp")
        if not isinstance(item, dict) or set(item) != set(fields) or not all(
                isinstance(v, str) for v in item.values()):
            raise ValueError("invalid_selection")
        if item["revision"] != self.revision:
            raise ValueError("stale_revision")
        key = tuple(item[f] for f in fields)
        if key not in self.keys:
            raise ValueError("unreleased_lesson")
        return key

    def change(self, actor, action, student, selections):
        if action not in ("assign", "revoke"):
            raise ValueError("invalid_action")
        with self._access(actor, action, student, selections) as (db, _):
            if not isinstance(selections, list) or not selections:
                raise ValueError("invalid_selection")
            for item in selections:
                key = (*self.scope, student, *self._key(item))
                if action == "assign":
                    db.execute("""INSERT INTO assignments VALUES(?,?,?,?,?,?,?,1,0)
                        ON CONFLICT DO UPDATE SET active=1""", key)
                elif not db.execute("""UPDATE assignments SET active=0 WHERE tenant=? AND teacher=?
                        AND student=? AND course=? AND revision=? AND chapter=? AND kp=? AND active=1""", key).rowcount:
                    raise ValueError("not_assigned")
                if action == "revoke":
                    db.execute("""DELETE FROM course_enrollment WHERE tenant=? AND teacher=? AND student=?
                                  AND course=? AND revision=? AND chapter=? AND kp=?""", key)

    def _rows(self, db, student=None):
        rows = db.execute("""SELECT student,course,revision,chapter,kp,completed FROM assignments
            WHERE tenant=? AND teacher=? AND revision=? AND active=1 AND (? IS NULL OR student=?)""",
                          (*self.scope, self.revision, student, student))
        return [dict(r, completed=bool(r["completed"])) for r in rows if r["student"] in self.students
                and (r["course"], r["revision"], r["chapter"], r["kp"]) in self.keys]

    def dashboard(self, actor):
        with self._access(actor, "dashboard") as (db, _):
            audit = []
            for row in db.execute("""SELECT * FROM course_audit WHERE tenant=? AND teacher=?
                                      ORDER BY rowid DESC LIMIT 50""", self.scope):
                detail = json.loads(row["detail"])
                ids = {i["course"] for i in detail if isinstance(i, dict) and isinstance(i.get("course"), str)
                       and i["course"] in self.catalog} if isinstance(detail, list) else set()
                audit.append(dict(time=row["time"], action=row["action"], student=row["student"],
                                  course=next(iter(ids)) if len(ids) == 1 else "",
                                  count=len(detail) if isinstance(detail, list) else 0,
                                  result=row["result"], revision=row["revision"]))
            return dict(teacher=self.teacher.id, students=[dict(id=k, name=v) for k, v in self.students.items()],
                        courses=list(self.catalog.values()), assignments=self._rows(db), audit=audit)

    def progress(self, actor):
        with self._access(actor, "progress", actor.id) as (db, _):
            rows = self._rows(db, actor.id)
            return dict(assignments=rows, total=len(rows), completed=sum(r["completed"] for r in rows))

    def _assigned(self, db, student, item):
        key = (*self.scope, student, *self._key(item))
        if not db.execute("""SELECT 1 FROM assignments WHERE tenant=? AND teacher=? AND student=?
                AND course=? AND revision=? AND chapter=? AND kp=? AND active=1""", key).fetchone():
            raise PermissionError("not_assigned")
        return key

    @contextmanager
    def admit(self, actor, item, expected):
        with self._access(actor, "open", actor.id, [item]) as (db, _):
            self._assigned(db, actor.id, item)
            if item != expected:
                raise PermissionError("binding_mismatch")
            yield

    def require_assignment(self, actor, item):
        with self._access(actor, "room", actor.id) as (db, _):
            self._assigned(db, actor.id, item)

    def lesson(self, actor, item):
        with self._access(actor, "lesson", actor.id) as (db, release):
            self._assigned(db, actor.id, item)
            link = dict(path=item["chapter"], target=item["kp"])
            lesson = next(l for l in release["lessons"] if all(l[k] == v for k, v in link.items()))
            return dict(plans=lesson["plans"], questions=[dict(q, links=[link]) for q in release["questions"]
                                                         if link in q["links"]])

    def observe(self, actor, item, snapshot, runtime, *, opening_kp=None):
        """Credit only a new pass after this assignment opened the verified native room."""
        lesson = snapshot["lesson_id"]
        plan = snapshot["lesson"]["plan"]["version_id"]
        version = snapshot["version"]
        statuses = {k["id"]: k["status"] for k in snapshot["progress"]["kps"]}
        with self._access(actor, "observe", actor.id) as (db, _):
            key = self._assigned(db, actor.id, item)
            if opening_kp and statuses.get(opening_kp) in ("pending", "current"):
                inserted = db.execute("""INSERT OR IGNORE INTO course_enrollment VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                                      (*key, lesson, plan, runtime, version, opening_kp))
                if inserted.rowcount:
                    self._audit(db, actor, "enroll", actor.id, [dict(item, lesson=lesson, version=version)], "ok")
            row = db.execute("""SELECT bff_kp FROM course_enrollment WHERE tenant=? AND teacher=? AND student=?
                AND course=? AND revision=? AND chapter=? AND kp=? AND lesson=? AND plan=? AND runtime=?
                AND start_version<?""", (*key, lesson, plan, runtime, version)).fetchone()
            if row and statuses.get(row["bff_kp"]) == "passed":
                changed = db.execute("""UPDATE assignments SET completed=1 WHERE tenant=? AND teacher=? AND student=?
                    AND course=? AND revision=? AND chapter=? AND kp=? AND completed=0""", key)
                if changed.rowcount:
                    self._audit(db, actor, "complete", actor.id, [dict(item, lesson=lesson, version=version)], "ok")

    def classroom(self, actor, item, *, binding, snapshot, payload=None, action_id=None):
        """Server-only binding and LangGraph snapshot. No HTTP progress writes."""
        action = "submit" if payload is not None else "complete"
        with self._access(actor, action, actor.id, [item]) as (db, _):
            key = self._assigned(db, actor.id, item)
            expected = dict(tenant_id=actor.tenant, student_id=actor.id, course_id=item["course"],
                            course_revision=self.revision, chapter=item["chapter"], kp_id=item["kp"])
            if (any(binding.get(k) != v for k, v in expected.items()) or not binding.get("lesson_id")
                    or snapshot.get("lesson_id") != binding["lesson_id"]):
                raise PermissionError("binding_mismatch")
            if payload is not None:
                if payload.get("kpId") != item["kp"]:
                    raise PermissionError("binding_mismatch")
                return self.repo.formal_submit(self.revision, item["chapter"], payload, snapshot,
                                               binding, action_id=action_id)
            progress = snapshot.get("progress") or {}
            rows = progress.get("kps") if isinstance(progress, dict) else None
            kp_id = binding.get("bff_kp_id", item["kp"])
            if not isinstance(rows, list) or not any(
                isinstance(row, dict) and row.get("id") == kp_id and row.get("status") == "passed"
                for row in rows
            ):
                raise ValueError("mastery_required")
            db.execute("""UPDATE assignments SET completed=1 WHERE tenant=? AND teacher=? AND student=?
                          AND course=? AND revision=? AND chapter=? AND kp=?""", key)
