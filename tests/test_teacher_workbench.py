"""Teacher workbench API: content library, audit queue/write-back, students overview."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.app import create_app
from app.content_review import ReviewError, apply_review_action
from app.seed import ensure_schema, seed_ch23
from app.ch23_source import CHAPTER_CODE, SRC


class TeacherWorkbenchTest(unittest.TestCase):
    token = "workbench-test-only-" + "b" * 32
    queue = "/api/teacher/audit/queue"
    review = "/api/teacher/audit/items/{}/review"
    item = "/api/teacher/content/items/{}"
    chapter = "/api/teacher/content/chapters/" + CHAPTER_CODE

    def setUp(self):
        self.now = 1_500_000
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "test.sqlite"
        seed_ch23(self.path)
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.executescript("""
            INSERT INTO tenant VALUES (2,'other','Other',0,0,0);
            INSERT INTO app_user VALUES (3,1,'three@example.com','Unassigned',0,0,0,0);
            INSERT INTO app_user VALUES (4,2,'four@example.com','Other tenant',0,0,0,0);
            INSERT INTO app_user VALUES (5,1,'five@example.com','Disabled',0,1,0,0);
            INSERT INTO app_user VALUES (6,1,'six@example.com','Second Student',0,0,0,0);
            INSERT INTO chapter(id,subject_id,code,title,rel_path,ordinal,status,created_at,updated_at)
              VALUES (2,1,'draft-chapter','Draft Chapter','data/source/missing.html',24,0,0,0);
            INSERT INTO knowledge_point(id,chapter_id,code,anchor,title,ordinal,is_teachable,is_required,
              threshold,min_evidence,assessment_mode,created_at,updated_at)
              VALUES (11,2,'draft#kp','kp','Draft KP',1,1,1,1.0,0,1,0,0);
            INSERT INTO item(id,code,knowledge_point_id,purpose,status,created_at,updated_at)
              VALUES (100,'draft-chapter:q:kp:1',11,1,0,0,0);
            INSERT INTO item_version(id,item_id,version,stem,answer_type,gradeable,answer,answer_spec,
              status,is_current,provenance,created_at)
              VALUES (100,100,1,'Draft question',3,1,'draft answer','{"type":"short_text"}',3,0,
                      '{"review":{"decision":"pending_review","exceptions":[]}}',0);
            INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,
              time_budget_s,remaining_s,created_at,updated_at) VALUES (1,1,2,1,1,3,2400,0,0,0);
            INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,
              time_budget_s,remaining_s,created_at,updated_at) VALUES (2,1,6,1,1,3,2400,0,0,0);
            INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,
              time_budget_s,remaining_s,created_at,updated_at) VALUES (3,1,2,1,2,3,2400,0,0,0);
        """)
        self.answer("p1", 2, 1, 9, 2, source=0, created=10)
        self.regrade("p1", 2, started=self.now - 400_000, finished=None)
        self.answer("p2", 2, 1, 10, 4, source=2, created=11)
        self.regrade("p2", 4, started=self.now - 100_000, finished=None)
        self.answer("p3", 2, 1, 10, 1, source=0, created=12)
        self.answer("p4", 6, 2, 9, 5, source=0, created=13)
        self.answer("draft", 2, 3, 100, 2, source=0, created=14)
        self.db.commit()
        self.env = patch.dict(
            os.environ,
            AIT_REPORT_TOKEN=self.token,
            AIT_REPORT_TEACHER_ID="1",
            AIT_REPORT_STUDENT_IDS="2,5,6",
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = self.make_app(self.path)
        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)
        self.headers = {"Authorization": "Bearer " + self.token}

    def make_app(self, path):
        app = create_app(str(path), components="dev", auto_seed=False, now_fn=lambda: self.now)
        self.addCleanup(app.state.service.close)
        return app

    def answer(self, sid, student, lesson, item_version, verdict, *, source, created):
        self.db.execute(
            """INSERT INTO answer(submission_id,tenant_id,student_id,lesson_session_id,
               item_version_id,cycle,attempt_no,submitted,verdict,source,created_at)
               VALUES (?,1,?,?,?,0,1,?,?,?,?)""",
            (sid, student, lesson, item_version, "submitted-" + sid, verdict, source, created),
        )

    def regrade(self, sid, original, *, started, finished):
        self.db.execute(
            "INSERT INTO answer_regrade VALUES (?,?,?,?,?)",
            (sid, original, started, finished, None),
        )

    def get(self, path, status=200):
        result = self.client.get(path, headers=self.headers)
        self.assertEqual(result.status_code, status, result.text)
        self.assertIn("no-store", result.headers["cache-control"])
        return result.json()

    def post(self, path, body, status=200):
        result = self.client.post(path, headers=self.headers, json=body)
        self.assertEqual(result.status_code, status, result.text)
        self.assertIn("no-store", result.headers["cache-control"])
        return result.json()

    def snapshot_learning(self):
        return {
            table: [dict(row) for row in self.db.execute(f"SELECT * FROM {table} ORDER BY 1")]
            for table in ("answer", "kp_progress", "lesson_session", "event", "turn_log")
        }

    def approved_count(self, kp_id, purpose=None):
        sql = (
            "SELECT COUNT(*) FROM item i JOIN item_version iv ON iv.item_id=i.id "
            "WHERE i.knowledge_point_id=? AND i.status=0 AND iv.is_current=1 AND iv.status=4"
        )
        params = [kp_id]
        if purpose is not None:
            sql += " AND i.purpose=?"
            params.append(purpose)
        return int(self.db.execute(sql, params).fetchone()[0])

    # ------------------------------------------------------------ auth

    def test_auth_required_and_scoped(self):
        paths = [
            "/api/teacher/students",
            "/api/teacher/content/chapters",
            self.chapter,
            self.chapter + "/source",
            self.item.format("iv_14"),
            self.queue,
            "/api/teacher/audit/items/iv_14/history",
        ]
        for path in paths:
            self.assertEqual(self.client.get(path).status_code, 401, path)
            self.assertEqual(
                self.client.get(path, headers={"Authorization": "Bearer bad"}).status_code,
                401, path,
            )
        self.assertEqual(
            self.client.post(self.review.format("iv_14"), json={"action": "approve"}).status_code,
            401,
        )
        self.assertEqual(self.client.post("/api/auth/dev-login", json={}).status_code, 200)
        self.assertEqual(self.client.get(self.queue).status_code, 401)
        for key, value in (("AIT_REPORT_TOKEN", ""), ("AIT_REPORT_TOKEN", "short"),
                           ("AIT_REPORT_TEACHER_ID", "2"), ("AIT_REPORT_STUDENT_IDS", "*")):
            with patch.dict(os.environ, {key: value}):
                self.get(self.queue, 403)
        with patch.dict(os.environ, AIT_REPORT_TEACHER_ID="2"):
            self.get(self.queue, 403)
        self.db.execute("UPDATE app_user SET status=1 WHERE id=1")
        self.db.commit()
        self.get(self.queue, 403)

    def test_students_overview_counts_only_authorized_published(self):
        data = self.get("/api/teacher/students")
        self.assertEqual([s["id"] for s in data["students"]], ["2", "6"])
        by_id = {s["id"]: s for s in data["students"]}
        self.assertEqual(by_id["2"]["display_name"], "Demo Student")
        self.assertEqual((by_id["2"]["pending_count"], by_id["2"]["awaiting_review_count"]), (2, 1))
        self.assertEqual((by_id["6"]["pending_count"], by_id["6"]["awaiting_review_count"]), (1, 0))
        self.assertEqual([c["id"] for c in data["chapters"]], [CHAPTER_CODE])
        self.assertNotIn("email", json.dumps(data))
        roster = self.get("/api/teacher/roster")
        self.assertEqual([s["id"] for s in roster["students"]], ["2", "6"])

    # ------------------------------------------------------------ content library

    def test_content_library_structure_source_and_draft_exclusion(self):
        chapters = self.get("/api/teacher/content/chapters")["chapters"]
        self.assertEqual(len(chapters), 1)
        ch = chapters[0]
        self.assertEqual(ch["id"], CHAPTER_CODE)
        self.assertEqual((ch["kp_count"], ch["item_count"], ch["pending_count"], ch["approved_count"]),
                         (10, 22, 8, 14))
        self.assertTrue(ch["source_available"])

        chapter = self.get(self.chapter)
        self.assertEqual(len(chapter["knowledge_points"]), 10)
        kps = {kp["anchor"]: kp for kp in chapter["knowledge_points"]}
        self.assertEqual(kps["heat"]["counts"], {"examples": 1, "practices": 2, "pending": 0})
        self.assertEqual(kps["home"]["counts"], {"examples": 1, "practices": 2, "pending": 1})
        self.assertEqual(kps["formula-sheet"]["is_teachable"], False)
        table = next(b for b in kps["heat"]["blocks"] if b["kind_name"] == "table")
        self.assertEqual(table["payload"]["headers"], ["Quantity", "Symbol", "Unit"])
        self.assertEqual(len(table["payload"]["rows"]), 6)
        self.assertTrue(any(b["kind_name"] == "equation" for b in kps["heat"]["blocks"]))
        self.assertEqual(len(kps["heat"]["equations"]), 1)
        self.assertEqual(len(kps["filament"]["visuals"]), 4)
        self.assertEqual({v["kind"] for v in kps["filament"]["visuals"]}, {"svg", "html"})
        self.assertTrue(all(v["url"].startswith("/assets/") for v in kps["filament"]["visuals"]))
        heat_items = {i["label"]: i for i in kps["heat"]["items"]}
        self.assertEqual(heat_items["Q1"]["review_status"], "approved")
        self.assertEqual(heat_items["Q1"]["answer_type_name"], "numeric")
        self.assertEqual(heat_items["Q1"]["knowledge_point"]["anchor"], "heat")
        home_items = {i["label"]: i for i in kps["home"]["items"]}
        self.assertEqual(home_items["Q12"]["review_status"], "pending_review")
        filament_items = {i["label"]: i for i in kps["filament"]["items"]}
        self.assertTrue(filament_items["Q5"]["retired"])
        self.assertEqual(filament_items["Q5"]["item_status"], 1)

        # Alias /chapters/ch23 resolves to published ch23.
        self.assertEqual(self.get("/api/teacher/content/chapters/ch23")["code"], CHAPTER_CODE)

        q12 = self.get(self.item.format("iv_14"))
        self.assertEqual(q12["label"], "Q12")
        self.assertEqual(q12["knowledge_point"]["anchor"], "home")
        self.assertEqual(q12["input_spec"]["kind"], "short_text")
        self.assertIn("meter", q12["stem"].lower())
        self.assertTrue(q12["answer"])
        self.assertTrue(q12["solution_steps"])
        self.assertEqual(q12["source_locator"]["anchor"], "home")
        self.assertEqual(q12["source_locator"]["number"], 12)
        self.assertEqual(q12["history"], [])
        self.assertEqual([e["rule"] for e in q12["review"]["exceptions"]],
                         ["multi_subpart_without_rubric"])
        self.assertEqual(q12["media_checks"], [])

        q1 = self.get(self.item.format("iv_9"))
        self.assertEqual(q1["input_spec"]["kind"], "numeric")
        self.assertEqual([f["key"] for f in q1["input_spec"]["fields"]], ["R", "P", "W"])
        self.assertEqual(len(q1["answer_spec"]["fields"]), 3)
        self.assertEqual(q1["review"]["decision"], "auto_approved")

        q6 = self.get(self.item.format("iv_12"))
        self.assertIn("visual_reference_unbound",
                      {a["rule"] for a in q6["review"]["advisories"]})
        self.assertEqual(len(q6["kp_visuals"]), 4)
        self.assertTrue(all(v["url"].startswith("/assets/") for v in q6["kp_visuals"]))

        # Draft chapter, draft item and missing paths are not exposed.
        self.get("/api/teacher/content/chapters/draft-chapter", 404)
        self.get(self.item.format("iv_100"), 404)
        self.get("/api/teacher/content/chapters/draft-chapter/source", 404)
        self.get(self.item.format("iv_9999"), 404)
        self.get(self.item.format("bad-id"), 400)

        source = self.get(self.chapter + "/source")
        self.assertEqual(source["path"], "data/source/ch23.html")
        self.assertEqual(source["sha256"], hashlib.sha256(SRC.read_bytes()).hexdigest())
        self.assertEqual(source["bytes"], len(SRC.read_bytes()))
        self.assertIn("<!doctype html>", source["html"].lower())
        self.assertIn('id="heat"', source["html"])
        # Alias also works.
        self.assertEqual(self.get("/api/teacher/content/chapters/ch23/source")["sha256"],
                         source["sha256"])

    def test_source_path_outside_repo_is_rejected(self):
        for rel_path in ("../outside.html", "/etc/passwd", ""):
            self.db.execute("UPDATE chapter SET rel_path=? WHERE id=1", (rel_path,))
            self.db.commit()
            self.get(self.chapter + "/source", 404)
            self.assertFalse(self.get("/api/teacher/content/chapters")["chapters"][0]["source_available"])

    # ------------------------------------------------------------ audit queue

    def test_audit_queue_exceptions_reasons_and_history_fields(self):
        queue = self.get(self.queue)
        self.assertEqual(queue["rule_set"], "import-review-v1")
        self.assertEqual(queue["counts"], {
            "total": 22, "auto_approved": 14, "teacher_approved": 0,
            "pending_review": 8, "rejected": 0, "retired": 1,
        })
        self.assertEqual([i["label"] for i in queue["items"]],
                         ["Q5", "Q12", "Q14", "Q16", "Q19", "Q20", "Q21", "Q22"])
        by_label = {i["label"]: i for i in queue["items"]}
        self.assertTrue(by_label["Q5"]["retired"])
        self.assertEqual(by_label["Q5"]["knowledge_point"]["anchor"], "filament")
        self.assertEqual(
            {e["rule"] for e in by_label["Q5"]["exceptions"]},
            {"unscorable_item", "manual_drawing_grading"},
        )
        self.assertEqual({e["rule"] for e in by_label["Q12"]["exceptions"]},
                         {"multi_subpart_without_rubric"})
        self.assertEqual({e["rule"] for e in by_label["Q19"]["exceptions"]}, {"wide_tolerance"})
        self.assertEqual({e["rule"] for e in by_label["Q20"]["exceptions"]}, {"intermediate_fields"})
        self.assertEqual({e["rule"] for e in by_label["Q21"]["exceptions"]},
                         {"intermediate_fields", "wide_tolerance"})
        self.assertEqual({e["rule"] for e in by_label["Q22"]["exceptions"]}, {"intermediate_fields"})
        self.assertEqual({e["rule"] for e in by_label["Q14"]["exceptions"]},
                         {"multi_subpart_without_rubric"})
        for item in queue["items"]:
            self.assertEqual(item["answer_type_name"] in ("numeric", "short_text"), True)
            self.assertIn("history", item)
            self.assertEqual(item["history"], [])
            self.assertEqual(item["status"], 3)
            self.assertFalse(item["is_current"])
        # Auto-approved item is not in the exception queue but is reviewable later.
        self.assertNotIn("Q1", by_label)
        self.assertEqual(self.get("/api/teacher/audit/queue?chapter_code=" + CHAPTER_CODE)["items"].__len__(), 8)
        self.assertEqual(self.get("/api/teacher/audit/queue?chapter_id=ch23")["counts"]["pending_review"], 8)
        self.get("/api/teacher/audit/queue?chapter_code=missing", 404)

    # ------------------------------------------------------------ review writes

    def test_approve_replay_conflict_threshold_and_history_preservation(self):
        learning_before = self.snapshot_learning()
        self.assertEqual(self.approved_count(4, purpose=1), 1)
        body = {
            "action": "approve",
            "note": "rubric ok",
            "expected_status": 3,
            "expected_review_id": 0,
            "request_id": "approve-home-12",
        }
        result = self.post(self.review.format("iv_14"), body)
        self.assertFalse(result["replayed"])
        item = result["item"]
        self.assertEqual((item["status"], item["is_current"]), (4, True))
        self.assertEqual(item["decision"], "teacher_approved")
        self.assertEqual(item["reviewed_by"], 1)
        self.assertEqual(item["reviewed_at"], self.now)
        self.assertEqual(item["review_note"], "rubric ok")
        self.assertEqual(item["review"]["auto_decision"], "pending_review")
        self.assertEqual(item["review"]["rules_passed"], item["rules_passed"])
        self.assertEqual([e["rule"] for e in item["review"]["exceptions"]],
                         ["multi_subpart_without_rubric"])
        self.assertEqual(len(item["history"]), 1)
        hist = item["history"][0]
        self.assertEqual((hist["action"], hist["prev_status"], hist["new_status"]), ("approve", 3, 4))
        self.assertEqual((hist["prev_is_current"], hist["new_is_current"]), (False, True))
        self.assertEqual((hist["reviewer_id"], hist["reviewer_name"], hist["note"]),
                         (1, "Admin", "rubric ok"))
        # home now has Q11+Q12 -> min_evidence=2, threshold=0.75; new selection includes Q12.
        kp = self.db.execute(
            "SELECT assessment_mode,min_evidence,threshold FROM knowledge_point WHERE anchor='home'"
        ).fetchone()
        self.assertEqual((kp["assessment_mode"], kp["min_evidence"]), (0, 2))
        self.assertAlmostEqual(kp["threshold"], 0.75)
        self.assertEqual(self.approved_count(4, purpose=1), 2)
        queue = self.get(self.queue)
        self.assertEqual(queue["counts"]["pending_review"], 7)
        self.assertEqual(queue["counts"]["teacher_approved"], 1)
        self.assertNotIn("Q12", {i["label"] for i in queue["items"]})
        self.assertEqual(self.snapshot_learning(), learning_before)

        # Exact retry with stale expected_status replays without appending history.
        replay = self.post(self.review.format("iv_14"), body)
        self.assertTrue(replay["replayed"])
        self.assertEqual(len(replay["item"]["history"]), 1)
        self.assertEqual(replay["item"]["status"], 4)
        # Same request_id with different request is rejected.
        self.post(self.review.format("iv_14"), dict(body, action="pending_review", note="x"), 409)

        # Concurrent/stale state change does not overwrite.
        q14_approved = self.post(self.review.format("iv_16"), {
            "action": "approve", "expected_status": 3, "expected_review_id": 0,
            "request_id": "approve-earth-14",
        })
        conflict_book = self.client.post(
            self.review.format("iv_16"),
            headers=self.headers,
            json={"action": "changes_requested", "note": "late",
                  "expected_status": 3, "expected_review_id": 0,
                  "request_id": "late-earth-14"},
        )
        self.assertEqual(conflict_book.status_code, 409)
        err = conflict_book.json()["error"]
        self.assertEqual(err["code"], "review_conflict")
        self.assertEqual(err["details"]["current_status"], 4)
        self.assertEqual(err["details"]["latest_review_id"], q14_approved["review_id"])
        q14 = self.get(self.item.format("iv_16"))
        self.assertEqual(q14["status"], 4)
        self.assertEqual(len(q14["history"]), 1)
        # Wrong expected_review_id with matching status also conflicts.
        self.db.execute("UPDATE item_version SET status=3,is_current=0 WHERE id=16")
        self.db.commit()
        self.post(self.review.format("iv_16"), {
            "action": "approve", "expected_status": 3, "expected_review_id": 0,
        }, 409)

    def test_approve_supersedes_previous_current_version(self):
        # Q1 has current approved v1 (iv_9); add a pending v2 for the same item.
        self.db.execute(
            """INSERT INTO item_version(id,item_id,version,stem,answer_type,gradeable,answer,
               answer_spec,status,is_current,provenance,source_refs,media,created_at)
               VALUES (1000,9,2,'Q1 revised',0,1,'4.0','{"type":"numeric"}',3,0,
               '{"review":{"decision":"pending_review","decided_by":"auto_rules","exceptions":[{"rule":"x","detail":"d"}]}}',
               '[]','[]',0)"""
        )
        self.db.commit()
        res = self.post(self.review.format("iv_1000"), {
            "action": "approve", "expected_status": 3, "expected_review_id": 0,
            "request_id": "q1-v2-approve",
        })
        self.assertEqual((res["item"]["status"], res["item"]["is_current"]), (4, True))
        old = self.db.execute("SELECT status,is_current FROM item_version WHERE id=9").fetchone()
        self.assertEqual((old["status"], old["is_current"]), (6, 0))
        self.assertEqual(self.db.execute(
            "SELECT COUNT(*) FROM item_version WHERE item_id=9 AND is_current=1"
        ).fetchone()[0], 1)
        # Only the new current version counts toward the KP threshold.
        self.assertEqual(self.approved_count(1, purpose=1), 2)
        old_detail = self.get(self.item.format("iv_9"))
        self.assertEqual(old_detail["review_status"], "superseded")
        self.assertEqual(old_detail["history"], [])
        self.assertEqual(len(res["item"]["history"]), 1)

    def test_changes_pending_actions_rerereview_and_threshold_recompute(self):
        learning_before = self.snapshot_learning()
        self.assertEqual(self.approved_count(1, purpose=1), 2)
        # Note is required for changes_requested / pending_review.
        for action in ("changes_requested", "pending_review"):
            res = self.client.post(
                self.review.format("iv_9"), headers=self.headers,
                json={"action": action, "note": "   ", "expected_status": 4, "expected_review_id": 0},
            )
            self.assertEqual(res.status_code, 400, res.text)
            self.assertEqual(res.json()["error"]["details"]["field"], "note")
        self.assertEqual(self.get(self.item.format("iv_9"))["status"], 4)

        res = self.post(self.review.format("iv_9"), {
            "action": "changes_requested", "note": "check units",
            "expected_status": 4, "expected_review_id": 0, "request_id": "q1-changes",
        })
        q1_changes_id = res["review_id"]
        item = res["item"]
        self.assertEqual((item["status"], item["is_current"]), (3, False))
        self.assertEqual(item["decision"], "teacher_changes_requested")
        self.assertEqual(item["reviewed_by"], 1)
        self.assertEqual(item["review_note"], "check units")
        self.assertEqual(item["review_status"], "changes_requested")
        self.assertEqual(len(item["history"]), 1)
        self.assertEqual((item["history"][0]["prev_status"], item["history"][0]["new_status"]),
                         (4, 3))
        # Immediately removed from new selection; heat recomputed to one practice (2/3).
        self.assertEqual(self.approved_count(1, purpose=1), 1)
        heat = self.db.execute(
            "SELECT assessment_mode,min_evidence,threshold FROM knowledge_point WHERE anchor='heat'"
        ).fetchone()
        self.assertEqual((heat["assessment_mode"], heat["min_evidence"]), (0, 1))
        self.assertAlmostEqual(heat["threshold"], 2 / 3)
        queue = self.get(self.queue)
        by_label = {i["label"]: i for i in queue["items"]}
        self.assertIn("Q1", by_label)
        self.assertEqual(by_label["Q1"]["review_status"], "changes_requested")
        # Historical answer referencing iv_9 and learning tables are untouched.
        self.assertEqual(self.snapshot_learning(), learning_before)
        report = self.get("/api/teacher/students/2/report?chapter_id=" + CHAPTER_CODE)
        self.assertTrue(any(a["question_id"] == "iv_9" for p in report["points"] for a in p["attempts"]))

        # Re-review: approve again -> history is append-only; latest row decides status.
        again = self.post(self.review.format("iv_9"), {
            "action": "approve", "expected_status": 3, "expected_review_id": q1_changes_id,
            "request_id": "q1-approve",
        })
        q1_approve_id = again["review_id"]
        self.assertEqual(again["item"]["status"], 4)
        self.assertTrue(again["item"]["is_current"])
        self.assertEqual(again["item"]["review_note"], "teacher approved")
        self.assertEqual([h["action"] for h in again["item"]["history"]],
                         ["changes_requested", "approve"])
        self.assertEqual([h["new_status"] for h in again["item"]["history"]], [3, 4])
        self.assertEqual(again["item"]["decision"], "teacher_approved")
        self.assertEqual(self.approved_count(1, purpose=1), 2)
        self.assertAlmostEqual(
            self.db.execute("SELECT threshold FROM knowledge_point WHERE anchor='heat'").fetchone()[0],
            0.75,
        )
        # pending_review keeps status=3/is_current=0 with a distinct decision.
        pending = self.post(self.review.format("iv_9"), {
            "action": "pending_review", "note": "needs teacher 2",
            "expected_status": 4, "expected_review_id": q1_approve_id, "request_id": "q1-pending",
        })
        self.assertEqual(pending["item"]["decision"], "teacher_pending_review")
        self.assertEqual(pending["item"]["review_status"], "pending_review")
        self.assertEqual(len(pending["item"]["history"]), 3)
        self.assertEqual(self.approved_count(1, purpose=1), 1)

        # Example re-review via content library: removes/restores example availability.
        self.assertEqual(self.approved_count(1, purpose=0), 1)
        ex_changed = self.post(self.review.format("iv_1"), {
            "action": "changes_requested", "note": "example unclear",
            "expected_status": 4, "expected_review_id": 0, "request_id": "ex1-changes",
        })
        self.assertEqual(self.approved_count(1, purpose=0), 0)
        self.assertIn("例 1", {i["label"] for i in self.get(self.queue)["items"]})
        self.post(self.review.format("iv_1"), {
            "action": "approve", "note": "fixed note",
            "expected_status": 3, "expected_review_id": ex_changed["review_id"],
            "request_id": "ex1-approve",
        })
        self.assertEqual(self.approved_count(1, purpose=0), 1)

        # Energy: approve Q19 then Q20 brings explanation_only -> 1 (2/3) -> 2 (0.75).
        energy = lambda: self.db.execute(
            "SELECT assessment_mode,min_evidence,threshold FROM knowledge_point WHERE anchor='energy'"
        ).fetchone()
        self.assertEqual(tuple(energy()), (1, 0, 1.0))
        q19_approved = self.post(self.review.format("iv_19"), {
            "action": "approve", "expected_status": 3, "expected_review_id": 0,
        })
        self.assertEqual((energy()[0], energy()[1]), (0, 1))
        self.assertAlmostEqual(energy()[2], 2 / 3)
        self.post(self.review.format("iv_20"), {
            "action": "approve", "expected_status": 3, "expected_review_id": 0,
        })
        self.assertEqual((energy()[0], energy()[1]), (0, 2))
        self.assertAlmostEqual(energy()[2], 0.75)
        self.post(self.review.format("iv_19"), {
            "action": "changes_requested", "note": "tolerance",
            "expected_status": 4, "expected_review_id": q19_approved["review_id"],
        })
        self.assertEqual((energy()[0], energy()[1]), (0, 1))
        self.assertAlmostEqual(energy()[2], 2 / 3)

        # Retired Q5: approving records status=4/current but item remains retired and
        # never re-enters selection or threshold counts.
        res = self.post(self.review.format("iv_11"), {
            "action": "approve", "note": "keep retired",
            "expected_status": 3, "expected_review_id": 0,
        })
        self.assertEqual(res["item"]["status"], 4)
        self.assertTrue(res["item"]["retired"])
        self.assertEqual(
            self.db.execute("SELECT status FROM item WHERE id=11").fetchone()[0], 1,
        )
        self.assertEqual(self.approved_count(2, purpose=1), 1)
        filament = self.db.execute(
            "SELECT min_evidence,threshold FROM knowledge_point WHERE anchor='filament'"
        ).fetchone()
        self.assertEqual(filament["min_evidence"], 1)
        self.assertAlmostEqual(filament["threshold"], 2 / 3)
        self.assertEqual(self.snapshot_learning(), learning_before)

    def test_write_validation_history_endpoint_and_concurrent_review(self):
        self.post(self.review.format("iv_14"), {"action": "unknown"}, 400)
        self.post(self.review.format("iv_14"), {"action": "approve", "extra": 1}, 400)
        self.post(self.review.format("iv_14"), {"action": "approve", "expected_status": "3"}, 400)
        self.post(self.review.format("iv_14"), {"action": "approve", "note": "x" * 2001}, 400)
        self.post(self.review.format("iv_14"), {"action": "approve", "request_id": ""}, 400)
        self.post(self.review.format("iv_9999"), {"action": "approve"}, 404)
        self.post(self.review.format("iv_100"), {"action": "approve"}, 404)
        # Invalid JSON body.
        bad = self.client.post(
            self.review.format("iv_14"), headers=self.headers, content=b"{not json",
        )
        self.assertEqual(bad.status_code, 400)
        self.assertIn("no-store", bad.headers["cache-control"])
        # History endpoint starts empty and reflects actions.
        self.assertEqual(self.get("/api/teacher/audit/items/iv_14/history")["history"], [])
        self.post(self.review.format("iv_14"), {
            "action": "approve", "note": "ok", "expected_status": 3, "expected_review_id": 0,
            "request_id": "hist-1",
        })
        self.post(self.review.format("iv_14"), {
            "action": "changes_requested", "note": "revise", "expected_status": 4,
            "expected_review_id": 1, "request_id": "hist-2",
        })
        history = self.get("/api/teacher/audit/items/iv_14/history")
        self.assertEqual(history["item_version_id"], 14)
        self.assertEqual([h["action"] for h in history["history"]], ["approve", "changes_requested"])
        self.assertEqual([h["note"] for h in history["history"]], ["ok", "revise"])
        self.assertEqual([h["reviewer_id"] for h in history["history"]], [1, 1])

        # Concurrent optimistic writers: exactly one wins, the other gets a conflict.
        barrier = threading.Barrier(2)
        outcomes = []

        def run(request_id, action, note):
            barrier.wait()
            try:
                result = apply_review_action(
                    self.path, teacher_id=1, item_version_id=16, action=action, note=note,
                    expected_status=3, expected_review_id=0, request_id=request_id,
                    now_ms=self.now,
                )
                outcomes.append(("ok", result))
            except ReviewError as exc:
                outcomes.append((exc.code, exc))

        threads = [
            threading.Thread(target=run, args=("race-a", "approve", None)),
            threading.Thread(target=run, args=("race-b", "changes_requested", "nope")),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(code for code, _ in outcomes), ["ok", "review_conflict"])
        self.assertEqual(len(self.get("/api/teacher/audit/items/iv_16/history")["history"]), 1)

    def test_review_migration_keeps_answers_and_history_is_append_only(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        path = Path(work.name) / "legacy.sqlite"
        seed_ch23(path)
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        conn.executescript("""
            INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,
              time_budget_s,remaining_s,created_at,updated_at) VALUES (1,1,2,1,1,3,2400,0,0,0);
            INSERT INTO answer(submission_id,tenant_id,student_id,lesson_session_id,item_version_id,
              cycle,attempt_no,submitted,verdict,source,created_at)
              VALUES ('legacy-sub',1,2,1,9,0,1,'4.0',1,0,5);
            INSERT INTO kp_progress(tenant_id,student_id,chapter_id,kp_id,status,cycle,strategy,
              phase,attempts,replans,correct_n,wrong_n,evidence_n,level,state_version,updated_at)
              VALUES (1,2,1,1,1,0,0,2,1,0,1,0,1,1.0,0,0);
        """)
        conn.commit()
        answers_before = [dict(r) for r in conn.execute("SELECT * FROM answer ORDER BY id")]
        progress_before = [dict(r) for r in conn.execute("SELECT * FROM kp_progress ORDER BY kp_id")]
        versions_before = [dict(r) for r in conn.execute(
            "SELECT * FROM item_version ORDER BY id"
        )]
        # Simulate a pre-content_review database (v2 schema, learning history present).
        conn.executescript("DROP TRIGGER trg_content_review_no_update; "
                           "DROP TRIGGER trg_content_review_no_delete; "
                           "DROP TABLE content_review;")
        conn.commit()
        conn.close()

        # Opening the API adds the table additively without rebuilding the database.
        app = self.make_app(path)
        client = TestClient(app)
        self.addCleanup(client.close)
        check = sqlite3.connect(path)
        self.addCleanup(check.close)
        check.row_factory = sqlite3.Row
        self.assertEqual(check.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(
            check.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='content_review'")
            .fetchone()[0],
            "content_review",
        )
        self.assertEqual([dict(r) for r in check.execute("SELECT * FROM answer ORDER BY id")],
                         answers_before)
        self.assertEqual([dict(r) for r in check.execute("SELECT * FROM kp_progress ORDER BY kp_id")],
                         progress_before)
        self.assertEqual([dict(r) for r in check.execute("SELECT * FROM item_version ORDER BY id")],
                         versions_before)

        res = client.post(
            self.review.format("iv_14"), headers=self.headers,
            json={"action": "approve", "expected_status": 3, "expected_review_id": 0,
                  "request_id": "migrated-1"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(len(res.json()["item"]["history"]), 1)
        # Append-only history triggers reject UPDATE/DELETE.
        with self.assertRaises(sqlite3.IntegrityError):
            check.execute("UPDATE content_review SET note='x' WHERE id=1")
        with self.assertRaises(sqlite3.IntegrityError):
            check.execute("DELETE FROM content_review WHERE id=1")
        # ensure_schema also adds the table without rebuilding on a second legacy copy.
        work2 = tempfile.TemporaryDirectory()
        self.addCleanup(work2.cleanup)
        path2 = Path(work2.name) / "legacy2.sqlite"
        seed_ch23(path2)
        conn2 = sqlite3.connect(path2)
        conn2.executescript("DROP TRIGGER trg_content_review_no_update; "
                            "DROP TRIGGER trg_content_review_no_delete; "
                            "DROP TABLE content_review;")
        conn2.commit()
        conn2.close()
        conn3 = sqlite3.connect(path2)
        self.addCleanup(conn3.close)
        self.assertFalse(ensure_schema(conn3))
        self.assertIsNotNone(conn3.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='content_review'"
        ).fetchone())
