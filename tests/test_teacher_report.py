"""Teacher authorization and evidence projection against an isolated lesson DB."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.app import create_app
from api.config import redact_secrets
from app.seed import seed_ch23


class TeacherReportTest(unittest.TestCase):
    token = "report-test-only-" + "a" * 32
    roster = "/api/teacher/roster"
    report = "/api/teacher/students/2/report"

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        path = Path(work.name) / "test.sqlite"
        seed_ch23(path)
        app = create_app(str(path), components="dev", auto_seed=False)
        self.addCleanup(app.state.service.close)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.db = sqlite3.connect(path)
        self.addCleanup(self.db.close)
        self.db.executescript("""
            INSERT INTO tenant VALUES (2,'other','Other',0,0,0);
            INSERT INTO app_user VALUES (3,1,'three@example.com','Unassigned',0,0,0,0);
            INSERT INTO app_user VALUES (4,2,'four@example.com','Other tenant',0,0,0,0);
            INSERT INTO app_user VALUES (5,1,'five@example.com','Disabled',0,1,0,0);
            INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,
                time_budget_s,remaining_s,created_at,updated_at) VALUES (1,1,2,1,1,3,2400,0,0,0);
        """)
        env = patch.dict(os.environ, AIT_REPORT_TOKEN=self.token, AIT_REPORT_TEACHER_ID="1",
                         AIT_REPORT_STUDENT_IDS="2,4,5")
        env.start()
        self.addCleanup(env.stop)
        self.headers = {"Authorization": "Bearer " + self.token}

    def get(self, path, status=200):
        result = self.client.get(path, headers=self.headers)
        self.assertEqual(result.status_code, status, result.text)
        self.assertIn("no-store", result.headers["cache-control"])
        return result.json()

    def test_disabled_without_explicit_authority_and_no_student_cookie_access(self):
        self.assertNotIn(self.token, redact_secrets("Bearer " + self.token))
        self.assertEqual(self.client.post("/api/auth/dev-login", json={}).status_code, 200)
        for path in (self.roster, self.report):
            self.assertEqual(self.client.get(path).status_code, 401)
            self.assertEqual(self.client.get(path, headers={"Authorization": "Bearer bad"}).status_code, 401)
            for key, value in (("AIT_REPORT_TOKEN", ""), ("AIT_REPORT_TOKEN", "short"),
                               ("AIT_REPORT_TEACHER_ID", "2"), ("AIT_REPORT_STUDENT_IDS", "*")):
                with patch.dict(os.environ, {key: value}):
                    self.get(path, 403)

    def test_roster_is_scoped_and_authority_is_checked_on_each_request(self):
        roster = self.get(self.roster)
        self.assertEqual([s["id"] for s in roster["students"]], ["2"])
        self.assertNotIn("email", json.dumps(roster))
        for student in (1, 3, 4, 5, 999):
            self.get(f"/api/teacher/students/{student}/report", 403)
        self.get(self.report + "?chapter_id=missing", 403)
        self.get(self.report)
        for sql in ("UPDATE app_user SET status=1 WHERE id=1",
                    "UPDATE tenant SET status=1 WHERE id=1",
                    "UPDATE app_user SET status=1 WHERE id=2"):
            self.db.execute(sql)
            self.db.commit()
            self.get(self.report, 403)
            self.db.execute(sql.replace("status=1", "status=0"))
            self.db.commit()

    def answer(self, sid, item, verdict, submitted, *, support=None, attempt=1, source=0):
        self.db.execute(
            """INSERT INTO answer(submission_id,tenant_id,student_id,lesson_session_id,
               item_version_id,cycle,attempt_no,submitted,verdict,source,created_at)
               VALUES (?,1,2,1,?,0,?,?,?,?,1)""", (sid, item, attempt, submitted, verdict, source)
        )
        if support:
            props = {"hint_level": int(support == "hint"), "asked": support == "question"}
            self.db.execute(
                """INSERT INTO event(tenant_id,student_id,lesson_session_id,client_event_id,
                   name,props,source,created_at) VALUES (1,2,1,?,7,?,2,1)""", (sid, json.dumps(props))
            )

    def log(self, seq, kind, payload):
        self.db.execute(
            """INSERT INTO turn_log(tenant_id,lesson_session_id,turn_id,seq,entry_id,kind,payload,
               at_ms,created_at) VALUES (1,1,'t',?,?,?,?,0,0)""", (seq, f"entry{seq}", kind, json.dumps(payload))
        )

    def test_latest_results_and_revised_evidence(self):
        numeric = json.dumps({"R": "2*3*2", "P": "36", "W": "8640"})
        self.answer("first", 9, 1, numeric, support="independent")
        self.answer("retry", 9, 1, numeric, attempt=2)
        self.answer("last", 10, 0, "36 x 4", support="question")
        self.log(1, 0, {"kp_id": "kp_3"})
        self.log(2, 3, {"question_id": "iv_10", "_submission_id": "last", "_diagnosis": {
            "status": "candidate", "category": "calculation", "evidence": "36 x 4"}})
        self.log(3, 1, {"stage": "practice", "question": "我直接用了4分钟", "_diagnosis": {
            "status": "revised", "category": "unit", "evidence": "直接用了4分钟"}})
        self.db.commit()
        data = self.get(self.report)
        self.assertEqual(data["totals"], {"independent": 1, "repeat": 1, "incorrect": 1})
        heat, untested, explained = data["points"][:3]
        self.assertEqual((heat["status"], untested["status"], explained["status"]),
                         ("incorrect", "untested", "explained"))
        self.assertTrue(explained["explanation_only"])
        first, retry, last = heat["attempts"]
        self.assertEqual(first["submitted"], numeric)
        self.assertEqual(first["fields"][0]["value"], "2*3*2")
        self.assertEqual(retry["support"], "repeat")
        self.assertEqual(last["support"], "question")
        self.assertEqual(last["diagnosis"]["source"], "clarification")
        self.assertEqual(last["diagnosis"]["evidence"], "直接用了4分钟")
        self.assertIn("单位", heat["suggestion"])
        self.assertNotIn("answer_spec", json.dumps(data))
        self.assertNotIn("trace_id", json.dumps(data))

    def test_assistance_review_and_pending_preserved(self):
        self.answer("review", 9, 1, "review answer", source=2)
        self.answer("repeat", 9, 1, "practice", support="independent")
        self.answer("help", 10, 1, "with hint", support="hint")
        self.answer("pending", 10, 2, "unchanged", attempt=2)
        self.db.execute("INSERT INTO answer_regrade VALUES ('pending',2,1,2,'待复核')")
        self.db.commit()
        data = self.get(self.report)
        self.assertEqual(data["totals"], {"review": 1, "repeat": 1, "assisted": 1, "pending": 1})
        heat = data["points"][0]
        self.assertEqual(heat["status"], "pending")
        self.assertTrue(heat["attempts"][-1]["awaiting_review"])
        self.assertEqual(heat["attempts"][-1]["submitted"], "unchanged")
        self.db.execute("UPDATE answer SET verdict=3 WHERE submission_id='pending'")
        self.db.commit()
        self.assertEqual(self.get(self.report)["points"][0]["status"], "partial")

    def test_choice_labels_and_unknown_support_without_reference_answers(self):
        spec = {"type": "multi_part", "parts": [
            {"id": "pick", "label": "选择", "marks": 1, "input": {
                "kind": "choice", "options": [{"id": "a", "label": "升高"}, {"id": "b", "label": "降低"}],
                "correct": ["a"]}},
            {"id": "why", "label": "说明", "marks": 1, "input": {"kind": "short_text", "rubric": "private"}},
        ]}
        self.db.execute("UPDATE item_version SET answer_type=4,answer_spec=?,answer='secret' WHERE id=9",
                        (json.dumps(spec),))
        self.answer("legacy", 9, 1, json.dumps({"pick": {"kind": "choice", "selected": ["a"]}}))
        self.db.commit()
        data = self.get(self.report)
        attempt = data["points"][0]["attempts"][0]
        self.assertEqual(attempt["fields"], [{"label": "选择", "value": "升高"}, {"label": "说明", "value": ""}])
        self.assertEqual(attempt["support"], "unknown")
        self.assertNotIn("private", json.dumps(data))
        self.assertNotIn("secret", json.dumps(data))
