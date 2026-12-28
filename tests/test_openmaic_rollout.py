"""Offline release rehearsal only. No real reviewer, provider, or Runtime implied."""
import json
import sqlite3
import uuid
from contextlib import closing

from fastapi.testclient import TestClient

from api.openmaic import Gateway
from app.ch23_source import CHAPTER_CODE
from scripts.openmaic_local import build_app, prepare, stage_maths
from app.openmaic_authoring import Slot
from app.openmaic_rollout import Rollout
from scripts.openmaic_preview import course_input, preview
from tests.test_api_bff import ApiTestBase, FakeGrader
from tests.test_openmaic_authoring import FakeProvider


class RolloutTest(ApiTestBase):
    def setUp(self):
        super().setUp()
        self.db = self.make_db()
        self.slot = Slot("offline", FakeProvider(), 1, 2)
        self.queue = Rollout(self.db.with_name("authoring.sqlite"), self.slot)
        self.runtime = {}
        app = self.make_app(self.db, grader=FakeGrader(verdict=1, score=1.0, detail="正确"))
        app.state.openmaic = Gateway(self.queue, self.runtime)
        self.client = TestClient(app)
        self.login(self.client)

    def maths(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            return stage_maths(db)

    def test_loopback_rehearsal_scene_mapping(self):
        directory = self.db.parent / "rehearsal"
        prepare(directory)
        courses = json.loads((directory / "preview.json").read_text())["courses"]
        inventory = []
        for course in courses:
            book = course["course_id"]
            inventory.append(dict(course_id=book, id=book, source=course["source"],
                                  rehearsal_sha256=course["rehearsal_sha256"],
                                  segments=[dict(scene=p["scene"]["id"], segment=p["segment_id"],
                                                 type=p["scene"]["type"], runtimeScene=f"{book}-{i}")
                                            for i, p in enumerate(course["plans"])]))
        path = directory / "runtime.json"
        path.write_text(json.dumps(inventory))
        app = build_app(directory)
        self._services.append(app.state.service)
        self.client = TestClient(app)
        self.login(self.client)
        for course, chapter in zip(inventory, (CHAPTER_CODE, "maths-circles")):
            self.open(chapter)
            scene = course["segments"][0]
            self.assertEqual(self.room["current_scene_id"], scene["scene"])
            self.assertEqual(self.room["runtime_scenes"][scene["scene"]], scene["runtimeScene"])
            body = dict(binding=self.room["binding"], type="playback.breakpoint_saved",
                        payload=dict(scene_id=scene["scene"], runtime_scene_id="foreign",
                                     action_index=0, paused_reason="native"),
                        message_id=str(uuid.uuid4()), classroom_seq=1,
                        expected_version=self.room["expected_version"])
            self.assertEqual(self.client.post(self.url, json=body).status_code, 400)
            body["payload"]["runtime_scene_id"] = scene["runtimeScene"]
            self.assertTrue(self.client.post(self.url, json=body).json()["outcome"]["accepted"])
            self.assertEqual(self.client.get(self.url).json()["restore"]["payload"]["scene_id"], scene["scene"])
        inventory[0]["rehearsal_sha256"] = "stale"
        path.write_text(json.dumps(inventory))
        with self.assertRaisesRegex(ValueError, "reimport"):
            build_app(directory)

    def release(self, book, code, parent=None):
        q = self.queue
        if parent:
            rev = q.regenerate(parent, [q.preview(parent)["jobs"][0]["key"]], 1000000)
        else:
            rev = q.submit(book, {code: [course_input(book)]}, 1000000)
        while q.work(rev, self.slot):
            pass
        with self.assertRaises(ValueError):
            q.publish(rev)
        q.review(rev, "test-only", "simulated decision in temporary database")
        q.publish(rev)
        q.internal(book, "1", code, ["2"], evidence="test-only")
        self.runtime.setdefault(book, {})[str(rev)] = f"test-{rev}"
        return rev

    def open(self, code):
        lesson = self.open_lesson(self.client, code)
        self.lesson = lesson["lesson_id"]
        self.url = f"/api/lessons/{self.lesson}/openmaic"
        self.turn(self.client, self.lesson, self.action("start", lesson["snapshot"]["version"]))
        self.room = self.client.get(self.url).json()
        self.assertTrue(self.room["available"], self.room)

    def event(self, kind, accepted=True, **payload):
        body = dict(binding=self.room["binding"], expected_version=self.state(self.client, self.lesson)["version"],
                    message_id=str(uuid.uuid4()), classroom_seq=self.room["last_classroom_seq"]+1,
                    type=kind, payload=payload)
        response = self.client.post(self.url, json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.room = response.json()
        self.assertEqual(self.room["outcome"]["accepted"], accepted, self.room["outcome"])
        return self.room["outcome"]

    def test_dual_course_rehearsal(self):
        courses = preview()["courses"]
        self.assertEqual([len(c["plans"]) for c in courses], [2, 10])
        for course, code in zip(courses, (CHAPTER_CODE, self.maths())):
            book = course["course_id"]
            first = self.release(book, code)
            self.open(code)
            self.assertEqual(self.room["voice"]["tts"]["fallback"], "subtitles")
            self.assertEqual(len(self.room["plans"]), len(course["plans"]))
            with self.queue._transaction() as db:
                self.assertIsNone(self.queue.select(db, "2", code, "2"))
                self.assertIsNone(self.queue.select(db, "1", code, "9"))
            before = self.state(self.client, self.lesson)
            for plan in self.room["plans"]:
                scene = plan["scene"]
                self.event("playback.action_executed", scene_id=scene["id"], action_index=0,
                           action_type=scene["actions"][0]["type"])
                self.event("playback.breakpoint_saved", scene_id=scene["id"], action_index=0)
            self.event("discussion.start")
            self.event("discussion.skip")
            self.event("interrupt.start")
            for _ in range(2):
                self.event("follow_up.ask", text="为什么？", responder_id="2")
                self.event("follow_up.answer", False, text="其他人", responder_id="3")
                self.event("follow_up.answer", text="再想一想", responder_id="2")
            result = self.event("discussion.end")
            self.assertEqual(result["restore"]["payload"]["scene_id"], scene["id"])
            self.assertEqual(self.client.get(self.url).json()["restore"]["payload"], result["restore"]["payload"])
            self.event("replay.requested", False, scene_id=scene["id"], action_index=0)
            self.assertEqual(before, self.state(self.client, self.lesson))
            self.assertGreater(self.queue.report(first)["spent"], 0)
            self.queue.expand(book, evidence="test observation")
            with self.assertRaises(ValueError):
                self.queue.expand(book, evidence="second observation")
            second = self.release(book, code, first)
            self.assertEqual(self.client.get(self.url).json()["binding"]["course_version"], second)
            del self.runtime[book][str(second)]
            self.assertFalse(self.client.get(self.url).json()["available"])
            self.assertEqual(self.queue.published(book)["revision"], first)
            self.assertEqual(self.client.get(self.url).json()["binding"]["course_version"], first)
            with self.assertRaises(ValueError):
                self.queue.expand(book, evidence="blocked")
            with self.assertRaisesRegex(ValueError, "frozen"):
                self.queue.publish(first)
            self.queue.clear_freeze(book, expected_revision=second, evidence="test fix")
            self.assertEqual(self.queue.publish(first), first)

    def test_binding_and_sequence(self):
        self.release("physics_heat", CHAPTER_CODE)
        self.open(CHAPTER_CODE)
        message = dict(binding=self.room["binding"], type="discussion.start", payload={},
                       message_id=str(uuid.uuid4()), classroom_seq=1,
                       expected_version=self.room["expected_version"])
        for key in ("tenant_id", "student_id", "lesson_id", "course_id", "course_version"):
            bad = {**message, "binding": {**message["binding"], key: "unrelated"}}
            self.assertEqual(self.client.post(self.url, json=bad).status_code, 400)
        self.assertEqual(self.client.get(self.url).json()["last_classroom_seq"], 0)
        for decision in ("accept", "accept_duplicate"):
            result = self.client.post(self.url, json=message).json()
            self.assertEqual(result["outcome"]["decision"], decision)
            self.assertEqual(result["last_classroom_seq"], 1)
        self.assertEqual(self.client.get(self.url).json()["conversation"]["mode"], "discussion")
        self.client.cookies.clear()
        self.assertEqual(self.client.get(self.url).status_code, 401)

    def test_required_gate_only_backend_can_unlock(self):
        self.release("physics_heat", CHAPTER_CODE)
        self.open(CHAPTER_CODE)
        snap, _ = self.advance_until(self.client, self.lesson,
                                     lambda p, _: p["kind"] == "question" and p["stage"] == "practice")
        self.room = self.client.get(self.url).json()
        self.event("discussion.start", False)
        for finish in ("discussion.timeout", "discussion.end"):
            self.event("interrupt.start")
            self.event("discussion.skip", False)
            self.event(finish)
            self.assertTrue(self.room["gate"]["locked"])
        prompt = snap["prompt"]
        result = self.event("question.help_requested", prompt_id=prompt["prompt_id"],
                            question_id=prompt["question_id"], stage="practice", text="告诉我答案")
        self.assertEqual(result["student_action"]["type"], "hint")
        self.assertFalse(result["direct_answer"])
        hinted = self.turn(self.client, self.lesson, result["student_action"])[-1]["snapshot"]
        self.room = self.client.get(self.url).json()
        p = hinted["prompt"]
        self.assertEqual(p["question_id"], prompt["question_id"])
        out = self.event("formal.answer_submitted", prompt_id=p["prompt_id"],
                         questionVersionId=p["question_id"], attemptId="attempt:"+p["prompt_id"],
                         kpId=p["kp_id"], gate_id=self.room["gate"]["gate_id"],
                         lesson_session_id=self.lesson, practice_kind="practice",
                         input={"kind": "numeric", "values": {"R": "5.0", "P": "36", "W": "8640"}})
        self.assertTrue(self.room["gate"]["locked"])
        self.turn(self.client, self.lesson, out["student_action"])
        self.assertFalse(self.client.get(self.url).json()["gate"]["locked"])
