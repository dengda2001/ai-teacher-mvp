import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

from fastapi.testclient import TestClient

from api.dev_components import DevPlanner, DevTeacher
from api.view import iv_ext
from app.course_coverage import coverage_report
from app.course_import import read_course, stage_course
from infra.sqlite import open_store
from llm.grader import LLMGrader
from tests.test_api_bff import ApiTestBase

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "data/bank-review-v3/review.sqlite"


class CourseImportTests(ApiTestBase):
    def test_catalog_requires_login_and_never_charges(self):
        db = self.make_db()
        client = TestClient(self.make_app(db))
        self.assertEqual(client.get("/api/chapters").status_code, 401)
        self.login(client)
        with closing(sqlite3.connect(db)) as con, con:
            con.execute("UPDATE chapter SET code='other-course',title='Test'")
        self.assertEqual(client.get("/api/chapters").json()["chapters"][0]["chapter_id"], "other-course")
        with closing(sqlite3.connect(db)) as con:
            self.assertEqual(con.execute("SELECT SUM(delta) FROM credit_txn").fetchone()[0], 10)
        self.assertEqual(client.post("/api/lessons", json={}).json()["snapshot"]["chapter"]["id"], "other-course")

    @unittest.skipUnless(BANK.exists(), "requires the local V3 review snapshot")
    def test_financial_maths_lesson(self):
        plan = json.loads((ROOT / "data/pilots/financial-maths.json").read_text())
        answers = json.loads((ROOT / "tests/financial_maths_answers.json").read_text())
        with self.assertRaises(ValueError):
            read_course(BANK, dict(plan, sha256="different"))
        bundle = read_course(BANK, plan)
        db = self.make_db()
        gateway = Mock()
        gateway.complete_json.return_value = ({"series": {"verdict": "correct", "detail": "24 项且计息期正确"}}, None)
        client = TestClient(self.make_app(db, teacher=DevTeacher(), planner=DevPlanner(), grader=LLMGrader(gateway)))
        self.login(client)
        with closing(sqlite3.connect(db)) as con:
            con.execute("PRAGMA foreign_keys=ON")
            report = stage_course(con, bundle)
            cid = report["chapter_id"]
            coverage = report["coverage"]
            bundle["inventory"]["questions"].reverse()
            self.assertEqual(coverage_report(con, bundle["inventory"]), coverage)
            self.assertEqual(coverage["source_sha256"], plan["sha256"])
            self.assertEqual(sum(t["practices"]["available"] for t in coverage["targets"].values()), 10)
            self.assertIn("missing_visual", {i["reason"] for i in coverage["issues"]})
            with self.assertRaises(ValueError):
                stage_course(con, bundle)
            self.assertEqual(len(client.get("/api/chapters").json()["chapters"]), 1)
            self.assertTrue(set(report["preview_versions"]) <= set(coverage["item_versions"].values()))
            self.assertEqual(len(report["preview_versions"]), 20)
            self.assertEqual(report["review"]["auto_approved"], 20)
            self.assertEqual(report["review"]["pending_review"], 0)
            self.assertEqual(report["unplaced"], [])
            self.assertEqual(con.execute("PRAGMA foreign_key_check").fetchall(), [])
            row = con.execute(
                "SELECT status, is_current, reviewed_by, review_note, provenance "
                "FROM item_version WHERE id=?", (report["preview_versions"][0],)
            ).fetchone()
            self.assertEqual((row[0], row[1], row[2]), (4, 1, None))
            self.assertTrue(row[3].startswith("auto-approved: import-review-v1"))
            self.assertEqual(json.loads(row[4])["review"]["decided_by"], "auto_rules")
            # Enable only in this test's private temporary DB. Never change the bank.
            with con:
                con.execute("UPDATE chapter SET status=1 WHERE id=?", (cid,))
                con.executemany("UPDATE item_version SET status=4,is_current=1 WHERE id=?",
                                [(i,) for i in report["preview_versions"]])
            by_id = {iv_ext(vid): json.loads(refs)[0]["locator"] for vid, refs in con.execute(
                "SELECT id, source_refs FROM item_version WHERE is_current=1") if "locator" in refs}
        physics = self.open_lesson(client)
        maths = self.open_lesson(client, plan["chapter_id"])
        lesson_id = maths["lesson_id"]
        self.assertNotEqual(lesson_id, physics["lesson_id"])
        self.assertEqual(self.open_lesson(client, plan["chapter_id"])["lesson_id"], lesson_id)
        state = maths["snapshot"]
        self.assertEqual(len(state["progress"]["kps"]), 10)
        seen = []
        examples = 0
        for _ in range(90):
            prompt = state["prompt"]
            if not prompt:
                action = self.action("start", state["version"])
            elif prompt["kind"] == "summary":
                break
            elif prompt["kind"] == "question":
                loc = by_id[prompt["question_id"]]
                if prompt["stage"] == "example":
                    examples += 1
                    action = self.action("skip", state["version"])
                else:
                    self.assertEqual(prompt["stage"], "practice")
                    seen.append(loc)
                    action = self.action("submit", state["version"],
                                         input={"kind": "multi_part", "parts": answers[loc]})
            else:
                if prompt["kind"] == "feedback":
                    self.assertEqual(prompt["verdict"], "correct", prompt.get("detail"))
                action = self.action("continue", state["version"])
            state = self.turn(client, lesson_id, action)[-1]["snapshot"]
        self.assertEqual(examples, 10)
        self.assertCountEqual(seen, answers)
        self.assertTrue(state["progress"]["chapter_complete"])
        self.assertEqual(state["status"], "ended")
        self.assertEqual(sum(v.get("independent", 0) for v in state["prompt"]["lesson_evidence"].values()), 10)
        self.assertNotIn("source_sha256", json.dumps(state["prompt"]))
        with closing(sqlite3.connect(db)) as con:
            after = coverage_report(con, bundle["inventory"], student_id=2)
            self.assertEqual(sum(t["practices"]["answered"] for t in after["targets"].values()), 10)
            other = coverage_report(con, bundle["inventory"], student_id=1)
            self.assertFalse(any(t["practices"]["answered"] for t in other["targets"].values()))
        gateway.complete_json.assert_called_once()
        self.assertEqual(self.state(client, physics["lesson_id"])["version"], physics["snapshot"]["version"])
        statuses = {c["chapter_id"]: c["status"] for c in client.get("/api/chapters").json()["chapters"]}
        self.assertEqual(statuses[plan["chapter_id"]], "completed")
        self.assertEqual(statuses[physics["snapshot"]["chapter"]["id"]], "active")
        with closing(open_store(db)) as store:
            self.assertEqual(store.bff.balance(2), 8)
            self.assertEqual(store.repos.memory.load_pack(2, None, chapter_id=1), [])
            self.assertTrue(store.repos.memory.load_pack(2, None, chapter_id=cid))
