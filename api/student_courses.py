"""Student projections and assignment checks at the authenticated MAIC-09 boundary."""
import sqlite3

from api import errors
from app.openmaic_courses import Actor, Courses
from app.openmaic_new_book import NewBook
from app.openmaic_rollout import Blocker

UNAVAILABLE = dict(available=False, assignments=[])
FAILURES = (PermissionError, ValueError, KeyError, TypeError, sqlite3.Error, Blocker)


class StudentCourses:
    def __init__(self, path, gateway):
        self.gateway = gateway
        self.courses = Courses.from_config(path)
        if gateway:
            gateway.assignments = self

    def actor(self, service, student_id):
        student = service.get_student(student_id)
        if not student or student["role"] != 0:
            raise PermissionError("student_required")
        return Actor(str(student["tenant_id"]), "student", str(student_id))

    def _match(self, chapter, row):
        """One native room may expose only the assigned target and exact reviewed source."""
        item, runtime, source = self.courses.native[chapter]
        if not row or row["book"] != item["course"] or row["revision"] != runtime:
            raise PermissionError("runtime_mismatch")
        targets = row["chapters"][chapter]
        if (len(targets) != 1 or targets[0]["target"] != item["kp"]
                or NewBook._revision(item["chapter"], targets[0]["source"]["sha256"]) != source):
            raise PermissionError("source_mismatch")
        return item

    def _select(self, db, actor, chapter):
        row = self.gateway.rollout.select(db, actor.tenant, chapter, actor.id)
        item = self._match(chapter, row)
        if not self.gateway.runtime_id(row["book"], row["revision"]):
            raise PermissionError("runtime_missing")
        return item

    def listing(self, service, student_id):
        try:
            actor = self.actor(service, student_id)
            rows = self.courses.progress(actor)["assignments"]
        except FAILURES:
            return UNAVAILABLE
        titles = {(c["id"], l["chapter"], l["kp"]): l["title"]
                  for c in self.courses.catalog.values() for l in c["lessons"]}
        result = []
        for row in rows:
            course = self.courses.catalog[row["course"]]
            row.pop("student")
            chapter_id = None
            for chapter, (item, _, _) in self.courses.native.items():
                if self.gateway and all(row[k] == v for k, v in item.items()):
                    try:
                        with self.gateway.rollout._transaction() as db:
                            self._select(db, actor, chapter)
                            chapter_id = chapter
                    except FAILURES:
                        pass
                    break
            result.append(dict(row, chapter_id=chapter_id, subject=course["subject"], course_title=course["title"],
                               title=titles[(row["course"], row["chapter"], row["kp"])]))
        return dict(available=True, assignments=result)

    def lesson(self, service, student_id, item):
        try:
            projection = self.courses.lesson(self.actor(service, student_id), item)
        except FAILURES:
            raise errors.forbidden("未分配此知识点或课程已更新。") from None
        plans = []
        for plan in projection["plans"]:
            speech = [dict(type="speech", text=a["text"]) for a in plan["scene"]["actions"]
                      if a["type"] == "speech" and a.get("text")]
            plans.append(dict(title=plan["title"], role=plan["role"], scene=dict(actions=speech)))
        return dict(plans=plans, questions=[dict(id=q["id"], stem=q["stem"]) for q in projection["questions"]])

    def open_lesson(self, service, student_id, chapter, item, **options):
        # Serialize revocation and rollout changes with admission, before BFF credit is consumed.
        if not self.gateway or not isinstance(chapter, str) or chapter not in self.courses.native:
            raise errors.forbidden("课程已更新，请刷新分配清单。")
        try:
            actor = self.actor(service, student_id)
            with self.gateway.rollout._transaction() as db:
                expected = self._select(db, actor, chapter)
                with self.courses.admit(actor, item, expected):
                    return service.open_lesson(student_id, chapter, **options)
        except FAILURES:
            raise errors.forbidden("课程已更新，请刷新分配清单。") from None

    def open_room(self, actor, chapter, row, snap, anchors, *, opening):
        try:
            item = self._match(chapter, row)
            if opening:
                self.courses.observe(actor, item, snap, row["revision"], opening_kp=anchors[item["kp"]])
            else:
                self.courses.require_assignment(actor, item)
            return self.courses.revision
        except FAILURES:
            return None

    def sync(self, service, student_id, snapshot):
        """Run after committed turns and state recovery. Never alter the teaching response."""
        chapter = (snapshot.get("chapter") or {}).get("id")
        if (not self.gateway or chapter not in self.courses.native
                or not (snapshot.get("lesson") or {}).get("plan")
                or not any(k.get("status") == "passed" for k in (snapshot.get("progress") or {}).get("kps", []))):
            return
        try:
            actor = self.actor(service, student_id)
            with self.gateway.rollout._transaction() as db:
                item = self._select(db, actor, chapter)
                self.courses.observe(actor, item, snapshot, self.courses.native[chapter][1])
        except FAILURES:
            # A revoked, stale or unavailable assignment cannot receive credit.
            return
