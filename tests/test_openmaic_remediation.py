"""Exercise the real BFF/checkpoint and deterministic interleavings of the worker."""
import copy
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.openmaic_classroom import ClassroomController
from app.openmaic_remediation import Remediation, generate_lesson, read_context
from tests.test_api_bff import ApiTestBase, FakeGrader
from tests.test_openmaic_assessment import PRACTICE_INPUT
from tests.test_openmaic_classroom import _binding, _plans


class Deferred:
    def __init__(self):
        self.jobs = []

    def submit(self, fn, *args):
        self.jobs.append(lambda: fn(*args))

    def finish(self):
        self.jobs.pop(0)()


class RemediationTest(ApiTestBase):
    def setUp(self):
        super().setUp()
        db = self.make_db()
        self.cache = db.with_name("remediation.sqlite")
        self.grader = FakeGrader(verdict=0, score=0, detail="private feedback")
        app = self.make_app(db, grader=self.grader)
        self.service = app.state.service
        client = TestClient(app)
        self.login(client)
        self.lesson = self.open_lesson(client)["lesson_id"]
        self.before, _ = self.advance_until(
            client, self.lesson, lambda p, _: p.get("kind") == "question" and p.get("stage") == "practice",
        )
        self.action = str(uuid.uuid4())
        self.after = self.turn(client, self.lesson, {
            "type": "submit", "action_id": self.action, "input": PRACTICE_INPUT,
            "expected_version": self.before["version"],
        })[-1]["snapshot"]
        self.binding = _binding(self.after, self.lesson)
        self.plans = _plans()
        self.textbook = (self.after["lesson"].get("plan") or {}).get("source_sha256") or "edition"
        self.queue = Deferred()

    def open(self, *, binding=None, executor=None, **options):
        room = ClassroomController(binding or self.binding, self.plans)
        return Remediation(self.cache, room, self.service, executor or self.queue,
                           textbook=self.textbook, **options)

    def begin(self, session, cause="unit"):
        return session.begin(self.before, action_id=self.action, confirmed_cause=cause)

    def test_background_restart_hit_returns_without_evidence_or_budget_reset(self):
        calls = []

        def generate(key):
            calls.append(key)
            return generate_lesson(key)

        with ThreadPoolExecutor(1) as executor:
            view = self.begin(self.open(executor=executor, generate=generate))
            self.assertEqual(view["route"], "whiteboard")
        self.assertEqual(len(calls), 1)
        self.assertEqual(set(vars(calls[0])), {"textbook", "kp", "cause", "strategy", "generation"})
        self.assertIn("review_index", view["review"])
        self.clock[0] += 1500
        current = self.open()
        ready = current.resume()
        self.assertEqual(ready["route"], "lesson")
        self.assertEqual(ready["remaining_ms"], view["remaining_ms"]-1500)
        self.assertEqual(ready["review"], view["review"])
        self.assertEqual(self.begin(current), ready)
        self.assertEqual(current.return_mainline(self.action)["route"], "mainline")
        self.assertEqual(self.open().resume()["route"], "mainline")
        other = self.open(binding={**self.binding, "course_version": 2})
        self.assertEqual(other.resume()["route"], "mainline")
        self.assertEqual(self.begin(other)["plan_version"], ready["plan_version"])
        self.assertEqual(self.queue.jobs, [])
        self.assertEqual(len(self.grader.calls), 1)
        live = self.service.get_state(2, self.lesson)
        for field in ("timeline", "progress", "version", "prompt"):
            self.assertEqual(live[field], self.after[field])
        with closing(sqlite3.connect(self.cache)) as db:
            shared = str(db.execute("SELECT * FROM remediation_plan").fetchall())
            for private in (self.action, "private feedback", self.lesson, "8640"):
                self.assertNotIn(private, shared)

    def test_failure_timeout_and_duplicate_retry(self):
        def fail(_):
            raise TimeoutError("private failure")

        self.begin(self.open(generate=fail))
        self.queue.finish()
        session = self.open()
        self.assertEqual(session.resume()["job"], "failed")
        session.resume(retry=True)
        session.resume(retry=True)
        self.assertEqual(len(self.queue.jobs), 1)
        with patch("app.openmaic_remediation.time.time", return_value=10**11):
            self.assertEqual(session.resume()["job"], "failed")
        self.queue.finish()
        self.assertEqual(session.resume()["job"], "failed")
        self.assertEqual(session.resume(retry=True)["route"], "lesson")

    def test_late_return_and_cache_key_isolation(self):
        session = self.open()
        self.begin(session)
        self.begin(self.open())
        self.assertEqual(len(self.queue.jobs), 1)
        session.return_mainline(self.action)
        self.queue.finish()
        self.assertEqual(self.open().resume()["route"], "mainline")
        self.assertEqual(self.begin(self.open(generation="2"))["route"], "whiteboard")
        with self.assertRaisesRegex(ValueError, "attempt_conflict"):
            self.begin(session, "concept")
        with self.assertRaisesRegex(ValueError, "bridge_identity_mismatch"):
            self.open(binding={**self.binding, "tenant_id": "3"}).resume()

    def test_late_worker_never_changes_new_target_ended_passed_or_other_student(self):
        session = self.open()
        self.begin(session)
        self.queue.finish()
        base = read_context(self.service, self.binding)
        for change in ("passed", "ended", "expired", "other_kp", "pending", "correct", "new_prompt"):
            ctx = copy.deepcopy(base)
            snap = ctx["snapshot"]
            if change == "passed":
                ctx["passed"] = True
            elif change == "ended":
                snap["status"] = "ended"
            elif change == "expired":
                snap["server_time_ms"] = snap["lesson"]["ends_at_ms"]
            elif change == "other_kp":
                ctx["kp"] = "kp_other"
            elif change == "new_prompt":
                snap["prompt"]["prompt_id"] = "new"
            else:
                snap["prompt"]["verdict"] = change
            with self.subTest(change=change), patch("app.openmaic_remediation.read_context", return_value=ctx):
                self.assertEqual(self.open().resume()["route"], "mainline")
        with patch("app.openmaic_remediation.read_context", return_value=base):
            another = self.open(binding={**self.binding, "student_id": "3"})
            self.assertEqual(another.resume()["route"], "mainline")

    def test_replay_learned_only_and_restore_review_budget(self):
        ctx = read_context(self.service, self.binding, action_id=self.action)
        snap = ctx["snapshot"]
        kp = self.plans[0]["kp_id"]
        scene = self.plans[0]["scene"]["id"]
        snap["progress"]["kps"].append({"id": kp, "status": "passed"})
        snap["prompt"]["stage"] = "review"
        self.before["prompt"]["stage"] = "review"
        ctx["review"] = {"review_index": 1, "review_items": [12, 15],
                         "review_deadline_ms": snap["server_time_ms"] + 300}
        original = copy.deepcopy(snap)
        with patch("app.openmaic_remediation.read_context", return_value=ctx):
            current = self.open()
            with self.assertRaises(ValueError):
                current.replay("unknown")
            self.assertEqual(current.replay(scene)["effect"], "classroom_position")
            restored = self.open()
            self.assertEqual(restored.resume()["remaining_ms"], 300)
            self.assertEqual(restored.room.state["browse_position"]["scene_id"], scene)
            self.assertEqual(snap, original)
            self.assertEqual(restored.resume()["review"], ctx["review"])

    def test_invalid_attempt_preserves_replay_and_invalid_restore_falls_back(self):
        ctx = read_context(self.service, self.binding, action_id=self.action)
        scene = self.plans[0]["scene"]["id"]
        ctx["snapshot"]["progress"]["kps"].append({"id": self.plans[0]["kp_id"], "status": "passed"})
        with patch("app.openmaic_remediation.read_context", return_value=ctx):
            current = self.open()
            self.begin(current)
            current.replay(scene)
            with self.assertRaisesRegex(ValueError, "stale_attempt"):
                current.return_mainline("other")
            self.assertEqual(current.room.state["browse_position"]["scene_id"], scene)
            restored = self.open()
            restored.resume()
            self.assertEqual(restored.room.state["browse_position"]["scene_id"], scene)
            restored.return_mainline(self.action)
            restored.replay(scene)
            restored.return_mainline(self.action)
            self.assertEqual(restored.room.state["browse_position"]["scene_id"], scene)
            self.assertEqual(restored.return_mainline()["route"], "mainline")
            self.assertIsNone(restored.room.state["browse_position"])
            restored.replay(scene)
            with closing(sqlite3.connect(self.cache)) as db, db:
                db.execute("UPDATE remediation_browse SET scene='deleted'")
            fresh = self.open()
            self.assertEqual(fresh.resume()["route"], "mainline")
            self.assertIsNone(fresh.room.state["browse_position"])


class ReviewRemediationTest(ApiTestBase):
    def test_real_review_checkpoint_deadline_and_continue(self):
        from tests.test_api_bff import ReviewApiTest

        db = ReviewApiTest.make_review_db(self)
        app = self.make_app(db, grader=FakeGrader(verdict=0, score=0.0))
        client = TestClient(app)
        self.login(client)
        lesson = self.open_lesson(client)["lesson_id"]
        before = self.turn(client, lesson, self.action("start", 1))[-1]["snapshot"]
        action = self.action("submit", before["version"], input={
            "kind": "numeric", "values": {"I_each": "0.2", "I_total": "1", "I_after": "1"},
        })
        after = self.turn(client, lesson, action)[-1]["snapshot"]
        binding = _binding(after, lesson)
        queue = Deferred()

        def reopen():
            return Remediation(db.with_name("review.sqlite"), ClassroomController(binding, _plans()),
                               app.state.service, queue,
                               textbook=(after["lesson"].get("plan") or {}).get("source_sha256") or "edition")

        view = reopen().begin(before, action_id=action["action_id"], confirmed_cause="reading")
        self.assertEqual(view["route"], "whiteboard")
        self.assertEqual(view["review"]["review_index"], 1)
        self.assertEqual(view["remaining_ms"], 300000)
        self.clock[0] += 1000
        queue.finish()
        recovered = reopen().resume()
        self.assertEqual(recovered["route"], "lesson")
        self.assertEqual(recovered["remaining_ms"], 299000)
        self.assertEqual(view["review"], recovered["review"])
        reopen().return_mainline(action["action_id"])
        second = self.turn(client, lesson, self.action("continue", after["version"]))[-1]["snapshot"]
        self.assertEqual(second["prompt"]["progress"]["index"], 2)
        self.assertEqual(reopen().resume()["route"], "mainline")
