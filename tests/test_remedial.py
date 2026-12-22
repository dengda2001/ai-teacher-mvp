import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock

from app.seed import seed_ch23
from domain.enums import KPStatus, Verdict
from infra.sqlite.repos import SqliteStore
from runtime.teaching.contracts import GradeResult, RunContext
from runtime.teaching.nodes import decide, grade, prepare


class RemedialTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "lesson.sqlite"
        seed_ch23(self.path)
        self.store = SqliteStore(self.path)
        self.addCleanup(self.store.close)
        self.db = self.store.conn
        self.args = dict(student_id=2, chapter_id=1, product_code="single_40min", now_ms=100)
        with self.db:
            self.db.execute("INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) VALUES(1,2,2,1,1)")
        _, session = self.store.bff.open_lesson_atomic(**self.args)
        self.kp = self.db.execute(
            "SELECT id FROM knowledge_point WHERE is_required=1 AND assessment_mode=0 ORDER BY ordinal"
        ).fetchone()[0]
        self.version = self.store.items.approved_for_kp(self.kp, purpose=1)[0]["item_version_id"]
        with self.db:
            self.db.execute("UPDATE lesson_session SET status=2")
            self.db.execute("UPDATE kp_progress SET status=2")
            self.db.execute("UPDATE kp_progress SET status=3,cycle=2,strategy=4,wrong_n=1,evidence_n=1 WHERE kp_id=?", (self.kp,))
            self.db.execute(
                """INSERT INTO answer(submission_id,tenant_id,student_id,lesson_session_id,
                   item_version_id,cycle,attempt_no,verdict,source,created_at)
                   VALUES('old',1,2,?,?,2,1,0,0,90)""", (session["id"], self.version)
            )

    def test_concurrent_restart_and_fresh_evidence(self):
        barrier = Barrier(2)

        def open_once(_):
            with SqliteStore(self.path) as store:
                barrier.wait(timeout=5)
                return store.bff.open_lesson_atomic(**self.args, remedial=True)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(open_once, range(2)))
        self.assertCountEqual([r[0] for r in results], ["created", "active"])
        session = results[0][1]
        self.assertEqual(session["id"], results[1][1]["id"])
        self.assertEqual(self.db.execute("SELECT SUM(delta) FROM credit_txn").fetchone()[0], 0)
        self.assertEqual(self.store.bff.open_lesson_atomic(**self.args)[0], "active")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM kp_progress WHERE status<>2").fetchone()[0], 1)
        props = json.loads(self.db.execute(
            "SELECT props FROM event WHERE client_event_id=?",
            (f"lesson_started:{session['id']}",),
        ).fetchone()[0])
        self.assertTrue(props["remedial"])
        self.assertEqual(props["target_kp_ids"], [self.kp])
        ctx = RunContext("test", "thread", session["id"], self.kp, "grade", "practice")
        state = dict(student_id=2, tenant_id=1, chapter_id=1, lesson_session_id=session["id"])
        state.update(prepare(state, repos=self.store.repos, ctx=ctx))
        self.assertEqual((state["kp_id"], state["cycle"], state["answer_attempt"]), (self.kp, 3, 1))
        grader = Mock()
        grader.return_value = GradeResult(Verdict.CORRECT, 1)
        for item in state["context_pack"]["practice_items"]:
            state["current_item_version_id"] = item["item_version_id"]
            state.update(grade(state, repos=self.store.repos, ctx=ctx, grader=grader,
                               event={"answer": "ok"}, now_ms=110))
            cmd = decide(state, repos=self.store.repos, ctx=ctx, now_ms=111)
            if cmd.goto == "finish_kp":
                break
        self.assertEqual(cmd.update.get("kp_outcome"), KPStatus.PASSED)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM answer WHERE submission_id='old'").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT wrong_n FROM kp_progress WHERE kp_id=?", (self.kp,)).fetchone()[0], 0)

    def test_modes_and_unusable_items(self):
        bff = self.store.bff
        self.assertEqual(bff.open_lesson_atomic(**self.args)[0], "chapter_not_available")
        with self.db:
            self.db.execute("UPDATE kp_progress SET status=0 WHERE kp_id<>?", (self.kp,))
        self.assertEqual(bff.lesson_eligibility(2, 1)["kind"], "normal")
        self.assertEqual(bff.open_lesson_atomic(**self.args, remedial=True)[0], "chapter_not_available")
        with self.db:
            self.db.execute("UPDATE kp_progress SET status=2 WHERE kp_id<>?", (self.kp,))
            self.db.execute("UPDATE item SET status=1 WHERE knowledge_point_id=?", (self.kp,))
        self.assertEqual(bff.lesson_eligibility(2, 1)["kind"], "unavailable")

    def test_retired_product_is_rejected(self):
        with self.db:
            self.db.execute("UPDATE lesson_product SET status=1")
        result = self.store.bff.open_lesson_atomic(**self.args, remedial=True)
        self.assertEqual(result, ("product_missing", None))

    def test_multiple_targets_start_new_rounds_only_after_payment(self):
        with self.db:
            self.db.execute("UPDATE kp_progress SET status=3,cycle=5 WHERE kp_id=2")
            self.db.execute("UPDATE lesson_product SET credit_cost=2 WHERE code='single_40min'")
        offer = self.store.bff.lesson_eligibility(2, 1)
        self.assertEqual(len(offer["targets"]), 2)
        before = list(self.db.iterdump())
        self.assertEqual(self.store.bff.open_lesson_atomic(**self.args, remedial=True)[0],
                         "insufficient_credit")
        self.assertEqual(list(self.db.iterdump()), before)
        with self.db:
            self.db.execute("INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) VALUES(1,2,1,1,99)")
        status, session = self.store.bff.open_lesson_atomic(**self.args, remedial=True)
        self.assertEqual(status, "created")
        self.assertEqual(session["credits_charged"], 2)
        rows = self.db.execute(
            "SELECT kp_id,cycle,status FROM kp_progress WHERE status<>2 ORDER BY kp_id"
        ).fetchall()
        self.assertEqual([tuple(r) for r in rows], [(self.kp, 3, 1), (2, 6, 0)])

    def test_failure_rolls_back(self):
        self.db.execute("""CREATE TRIGGER fail_current BEFORE UPDATE ON kp_progress WHEN NEW.status=1
                           BEGIN SELECT RAISE(ABORT,'test failure'); END""")
        before = list(self.db.iterdump())
        with self.assertRaisesRegex(sqlite3.IntegrityError, "test failure"):
            self.store.bff.open_lesson_atomic(**self.args, remedial=True)
        self.assertEqual(list(self.db.iterdump()), before)
