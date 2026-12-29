import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from app.openmaic_courses import Actor, Courses
from scripts.openmaic_teacher import build_app, demo


class CourseTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.service = s = demo(Path(directory.name))
        self.teacher = s.teacher
        self.student = Actor("demo", "student", "s4")
        self.items = [dict(course=c["id"], revision=s.revision, chapter=l["chapter"], kp=l["kp"])
                      for c in s.catalog.values() for l in c["lessons"]]
        self.item = i = self.items[0]
        self.binding = dict(tenant_id="demo", student_id="s4", lesson_id="lesson", course_id=i["course"],
                            course_revision=s.revision, chapter=i["chapter"], kp_id=i["kp"])
        self.snapshot = dict(lesson_id="lesson", progress=dict(kps=[dict(id=i["kp"], status="passed")]))

    def test_atomic_assignment_and_audit(self):
        s = self.service
        for actor in [self.student, Actor("other", "teacher", self.teacher.id), Actor("demo", "teacher", "x")]:
            with self.assertRaises(PermissionError):
                s.change(actor, "assign", "s4", self.items)
            with self.assertRaises(PermissionError):
                s.dashboard(actor)
        with self.assertRaises(PermissionError):
            s.change(self.teacher, "assign", "unknown", self.items)
        for invalid in [dict(self.item, revision="old"), dict(self.item, kp="unknown")]:
            with self.assertRaises(ValueError):
                s.change(self.teacher, "assign", "s4", [self.item, invalid])
        self.assertEqual(s.progress(self.student)["total"], 0)
        results = {r["result"] for r in s.dashboard(self.teacher)["audit"]}
        self.assertTrue({"teacher_required", "stale_revision", "unknown_student", "unreleased_lesson"} <= results)
        for batch in [self.items[:8], self.items[:6], self.items[:3], self.items[:1], self.items[::3]]:
            s.change(self.teacher, "assign", "s4", batch)
            self.assertEqual(s.progress(self.student)["total"], len(batch))
            s.change(self.teacher, "revoke", "s4", batch)
            self.assertEqual(s.progress(self.student)["total"], 0)

    def test_progress_and_formal_submit(self):
        s, actor, i = self.service, self.student, self.item
        with self.assertRaises(PermissionError):
            s.lesson(actor, i)
        with self.assertRaises(PermissionError):
            s.progress(Actor("other", "student", actor.id))
        s.change(self.teacher, "assign", actor.id, self.items)
        self.assertEqual(s.progress(actor)["completed"], 0)
        for field in self.binding:
            with self.assertRaises(PermissionError):
                s.classroom(actor, i, binding={**self.binding, field: "foreign"}, snapshot=self.snapshot)
        with self.assertRaises(ValueError):
            s.classroom(actor, i, binding=self.binding, snapshot=dict(lesson_id="lesson", mastery=True))
        for row in [dict(id=i["kp"], status="current"), dict(id="other", status="passed")]:
            with self.assertRaises(ValueError):
                s.classroom(actor, i, binding=self.binding,
                            snapshot=dict(lesson_id="lesson", progress=dict(kps=[row])))
        q, = s.lesson(actor, i)["questions"]
        prompt = dict(kind="question", stage="practice", actions=[dict(id="submit")],
                      question_id=q["id"], prompt_id="p", kp_id=i["kp"])
        payload = dict(prompt_id="p", questionVersionId=q["id"], attemptId="attempt:p", kpId=i["kp"],
                       lesson_session_id="lesson", practice_kind="practice", input="x", mastery=True)
        action = s.classroom(actor, i, binding=self.binding, snapshot=dict(lesson_id="lesson", prompt=prompt,
                             version=7), payload=payload, action_id="a")
        self.assertEqual(action, dict(type="submit", action_id="a", expected_version=7, input="x"))
        self.assertEqual(s.progress(actor)["completed"], 0)
        s.classroom(actor, i, binding=self.binding, snapshot=self.snapshot)
        self.assertEqual(s.progress(actor)["completed"], 1)
        self.assertEqual(s.progress(Actor("demo", "student", "s1"))["completed"], 2)
        s.change(self.teacher, "revoke", actor.id, [i])
        self.assertEqual(s.progress(actor)["completed"], 0)
        with self.assertRaises(PermissionError):
            s.classroom(actor, i, binding=self.binding, snapshot=self.snapshot)
        s.change(self.teacher, "assign", actor.id, [i])
        self.assertEqual(s.progress(actor)["completed"], 1)

    def test_assignment_credit_requires_new_pass_in_same_native_room(self):
        s, actor, item = self.service, self.student, self.item
        s.change(self.teacher, "assign", actor.id, [item])
        def snapshot(status, version=1, plan=4, lesson="l"):
            return dict(lesson_id=lesson, lesson=dict(plan=dict(version_id=plan)), version=version,
                        progress=dict(kps=[dict(id="kp_1", status=status)]))

        s.observe(actor, item, snapshot("passed"), 3, opening_kp="kp_1")
        s.observe(actor, item, snapshot("passed", 2), 3)
        self.assertEqual(s.progress(actor)["completed"], 0)
        s.observe(actor, item, snapshot("current", 3), 3, opening_kp="kp_1")
        for snap, runtime in [(snapshot("passed", 3), 3), (snapshot("passed", 4, plan=5), 3),
                              (snapshot("passed", 4, lesson="other"), 3), (snapshot("passed", 4), 6)]:
            s.observe(actor, item, snap, runtime)
        self.assertEqual(s.progress(actor)["completed"], 0)
        s.change(self.teacher, "revoke", actor.id, [item])
        s.change(self.teacher, "assign", actor.id, [item])
        s.observe(actor, item, snapshot("passed", 4), 3)
        self.assertEqual(s.progress(actor)["completed"], 0)
        s.observe(actor, item, snapshot("current", 5), 3, opening_kp="kp_1")
        s.observe(actor, item, snapshot("passed", 6), 3)
        self.assertEqual(s.progress(actor)["completed"], 1)

    def test_activation_and_revision_isolation(self):
        s = self.service
        config = dict(tenant="demo", teacher=self.teacher.id, students=s.students, revision=s.revision,
                      courses=[dict(id="mechanics", title="M", subject="P", chapters=[self.item["chapter"]])])
        with self.assertRaises(ValueError):
            Courses(s.repo, evidence=" ", **config)
        with self.assertRaises(PermissionError):
            Courses(s.repo, evidence="test", **dict(config, tenant="other"))
        draft = s.repo.draft([self.item["chapter"]], actor=self.teacher.id)
        revision = s.repo.publish(draft, actor=self.teacher.id)
        with self.assertRaisesRegex(ValueError, "stale_revision"):
            s.change(self.teacher, "revoke", "s1", [self.item])
        with self.assertRaisesRegex(ValueError, "stale_revision"):
            s.progress(self.student)
        published = Courses(s.repo, evidence="test", **dict(config, revision=revision))
        self.assertEqual(published.dashboard(self.teacher)["assignments"], [])
        rev = s.repo.rollback(revision, actor=self.teacher.id)
        with self.assertRaises(ValueError):
            published.dashboard(self.teacher)
        new = Courses(s.repo, evidence="test", **dict(config, revision=rev))
        self.assertEqual(new.dashboard(self.teacher)["assignments"], [])
        new.change(self.teacher, "assign", "s1", [dict(self.item, revision=rev)])
        self.assertEqual(new.progress(Actor("demo", "student", "s1"))["completed"], 0)
        with closing(sqlite3.connect(s.repo.book.db)) as db:
            self.assertEqual(db.execute("SELECT SUM(completed) FROM assignments WHERE revision=?",
                                        (s.revision,)).fetchone()[0], 2)

    def test_teacher_api(self):
        with TestClient(build_app(self.service, "token", rehearsal=True)) as client:
            body = dict(student="s4", selections=[self.item])
            self.assertEqual(client.get("/api/courses").status_code, 401)
            self.assertEqual(client.post("/api/assign", json=body).status_code, 401)
            client.headers.update({"Authorization": "Bearer token"})
            self.assertTrue(client.get("/api/courses").json()["demo"])
            self.assertEqual(client.post("/api/complete", json=body).status_code, 409)
            for action in ("assign", "revoke"):
                rows = client.post("/api/" + action, json=body).json()["assignments"]
                self.assertEqual(any(r["student"] == "s4" for r in rows), action == "assign")
