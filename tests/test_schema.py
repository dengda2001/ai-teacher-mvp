"""M1a schema tests (stdlib unittest, zero third-party deps).

覆盖：21 表 + 1 视图；核心 CHECK / partial unique / FK；
      v_chapter_progress、账本余额、current item 查询；
      turn_idempotency / turn_log（P9 适配层持久化表）。

运行：python3 -m unittest tests.test_schema -v
"""
from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "db" / "schema.sql"


class SchemaTest(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.executescript(SCHEMA.read_text(encoding="utf-8"))
        self.con.execute("PRAGMA foreign_keys = ON")
        self._seed()

    def tearDown(self):
        self.con.close()

    def _seed(self):
        self.con.executescript(
            """
            INSERT INTO tenant(id,code,name,status,created_at,updated_at)
              VALUES(1,'demo','Demo School',0,0,0);
            INSERT INTO app_user(id,tenant_id,email,display_name,role,status,created_at,updated_at)
              VALUES(1,1,'admin@example.com','Admin',1,0,0,0),
                    (2,1,'student@example.com','Student',0,0,0,0);
            INSERT INTO subject(id,code,name,status,created_at,updated_at)
              VALUES(1,'physics','Physics',0,0,0);
            INSERT INTO chapter(id,subject_id,code,title,rel_path,ordinal,status,created_at,updated_at)
              VALUES(1,1,'ch23','Heating','ch23.html',23,1,0,0);
            INSERT INTO knowledge_point(id,chapter_id,code,anchor,title,ordinal,is_teachable,is_required,threshold,min_evidence,assessment_mode,created_at,updated_at)
              VALUES(1,1,'ch23#heat','heat','Heat',1,1,1,0.8,2,0,0,0),
                    (2,1,'ch23#rcd','rcd','RCD',2,1,1,1.0,0,1,0,0);
            INSERT INTO item(id,code,knowledge_point_id,purpose,difficulty,skill_tags,misconception,status,created_at,updated_at)
              VALUES(1,'q1',1,1,3,'[]',NULL,0,0,0);
            INSERT INTO item_version(id,item_id,version,stem,answer_type,gradeable,answer,answer_spec,status,is_current,created_at)
              VALUES(1,1,1,'What is P?',0,1,'460','{}',4,1,0);
            INSERT INTO lesson_product(id,code,kind,duration_s,max_chapters,credit_cost,price_cents,currency,status,created_at,updated_at)
              VALUES(1,'single_40min',1,2400,1,1,499,'EUR',0,0,0);
            INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,started_at,ends_at,time_budget_s,remaining_s,credits_charged,created_at,updated_at)
              VALUES(1,1,2,1,1,1,0,2400,2400,2400,1,0,0);
            INSERT INTO credit_txn(id,tenant_id,student_id,delta,reason,amount_cents,currency,method,payment_ref,lesson_session_id,created_by,created_at)
              VALUES(1,1,2,5,1,25000,'EUR',0,'R001',NULL,1,0),
                    (2,1,2,-1,2,0,NULL,NULL,NULL,1,2,0);
            INSERT INTO kp_progress(tenant_id,student_id,chapter_id,kp_id,status,cycle,strategy,current_item_id,phase,attempts,replans,correct_n,wrong_n,evidence_n,level,state_version,updated_at)
              VALUES(1,2,1,1,2,0,0,1,3,1,0,1,0,1,1.0,1,0),
                    (1,2,1,2,2,0,0,NULL,3,0,0,0,0,0,0.0,1,0);
            INSERT INTO answer(id,submission_id,tenant_id,student_id,lesson_session_id,item_version_id,cycle,attempt_no,strategy,submitted,verdict,score,source,time_s,trace_id,created_at)
              VALUES(1,'sub1',1,2,1,1,0,1,0,'460',1,1.0,0,1.0,NULL,0);
            INSERT INTO event(id,tenant_id,student_id,lesson_session_id,client_event_id,name,props,source,trace_id,created_at)
              VALUES(1,1,2,1,'ev1',4,'{}',0,NULL,0);
            """
        )
        self.con.commit()

    def _count(self, kind: str) -> int:
        row = self.con.execute(
            "SELECT COUNT(*) FROM sqlite_master "
            "WHERE type=? AND name NOT LIKE 'sqlite_%'",
            (kind,),
        ).fetchone()
        return row[0]

    # ---------------------------------------------------------------- objects

    def test_objects(self):
        self.assertEqual(self._count("table"), 21)
        self.assertEqual(self._count("view"), 1)
        self.assertEqual(
            self.con.execute("PRAGMA user_version").fetchone()[0], 2
        )
        names = {
            r[0]
            for r in self.con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        for required in (
            "tenant", "app_user", "subject", "chapter", "knowledge_point",
            "equation", "lesson_block", "visual", "item", "item_version",
            "lesson_product", "lesson_session", "credit_txn", "kp_progress",
            "answer", "answer_regrade", "content_review", "event", "student_memory",
            "turn_idempotency", "turn_log",
        ):
            self.assertIn(required, names)
        self.assertNotIn("mastery", names)
        self.assertNotIn("eval_case", names)
        self.assertNotIn("session", names)

    # ---------------------------------------------------------------- queries

    def test_chapter_view(self):
        row = self.con.execute(
            "SELECT kps_required,kps_passed,status,coverage,avg_level "
            "FROM v_chapter_progress WHERE student_id=2 AND chapter_id=1"
        ).fetchone()
        self.assertEqual(row[0], 2)   # 两个 required KP
        self.assertEqual(row[1], 2)   # 都 passed
        self.assertEqual(row[2], 2)   # mastered
        self.assertAlmostEqual(row[3], 1.0)
        # explanation_only 的 kp2 不进 avg_level
        self.assertAlmostEqual(row[4], 1.0)

    def test_balance(self):
        row = self.con.execute(
            "SELECT COALESCE(SUM(delta),0) FROM credit_txn WHERE student_id=2"
        ).fetchone()
        self.assertEqual(row[0], 4)   # +5 -1

    def test_current_item_query(self):
        row = self.con.execute(
            "SELECT COUNT(*) FROM item i "
            "JOIN item_version iv ON iv.item_id=i.id "
            "WHERE i.purpose=1 AND i.status=0 AND iv.is_current=1 AND iv.status=4"
        ).fetchone()
        self.assertEqual(row[0], 1)

    # ---------------------------------------------------------------- constraints

    def test_one_active_lesson(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,time_budget_s,credits_charged,created_at,updated_at) "
                "VALUES(2,1,2,1,1,1,2400,1,0,0)"
            )

    def test_one_current_version(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO item_version(id,item_id,version,stem,answer_type,gradeable,answer,status,is_current,created_at) "
                "VALUES(2,1,2,'v2',0,1,'460',4,1,0)"
            )

    def test_current_must_be_approved(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO item_version(id,item_id,version,stem,answer_type,gradeable,answer,status,is_current,created_at) "
                "VALUES(3,1,3,'v3',0,1,'460',0,1,0)"
            )

    def test_one_current_kp(self):
        self.con.execute(
            "UPDATE kp_progress SET status=1 WHERE student_id=2 AND kp_id=1"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "UPDATE kp_progress SET status=1 WHERE student_id=2 AND kp_id=2"
            )

    def test_trial_once(self):
        self.con.execute(
            "INSERT INTO credit_txn(id,tenant_id,student_id,delta,reason,amount_cents,created_at) "
            "VALUES(3,1,2,1,0,0,0)"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO credit_txn(id,tenant_id,student_id,delta,reason,amount_cents,created_at) "
                "VALUES(4,1,2,1,0,0,0)"
            )

    def test_lesson_credit_once(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO credit_txn(id,tenant_id,student_id,delta,reason,amount_cents,lesson_session_id,created_at) "
                "VALUES(5,1,2,-1,2,0,1,0)"
            )

    def test_duplicate_answer(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO answer(id,submission_id,tenant_id,student_id,lesson_session_id,item_version_id,cycle,attempt_no,strategy,submitted,verdict,score,source,time_s,trace_id,created_at) "
                "VALUES(2,'sub2',1,2,1,1,0,1,0,'460',1,1.0,0,1.0,NULL,0)"
            )

    def test_same_item_different_source_allowed(self):
        """同一题同 cycle/attempt，practice 与 diagnostic 可以各存一条。"""
        self.con.execute(
            "INSERT INTO answer(id,submission_id,tenant_id,student_id,lesson_session_id,item_version_id,cycle,attempt_no,strategy,submitted,verdict,score,source,time_s,trace_id,created_at) "
            "VALUES(3,'sub3',1,2,1,1,0,1,0,'460',1,1.0,2,1.0,NULL,0)"
        )
        count = self.con.execute(
            "SELECT COUNT(*) FROM answer WHERE student_id=2 AND item_version_id=1 "
            "AND cycle=0 AND attempt_no=1"
        ).fetchone()[0]
        self.assertEqual(count, 2)

    def test_chapter_id_not_null(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,time_budget_s,credits_charged,created_at,updated_at) "
                "VALUES(4,1,2,1,NULL,0,2400,1,0,0)"
            )

    def test_level_check(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "UPDATE kp_progress SET level=1.5 WHERE student_id=2 AND kp_id=1"
            )

    def test_memory_dedupe(self):
        self.con.execute(
            "INSERT INTO student_memory(id,tenant_id,student_id,kind,memory_key,content,confidence,evidence_count,source,status,last_seen_at,created_at,updated_at) "
            "VALUES(1,1,2,0,'heat:power_energy','confuses power/energy',0.6,1,0,0,0,0,0)"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO student_memory(id,tenant_id,student_id,kind,memory_key,content,confidence,evidence_count,source,status,last_seen_at,created_at,updated_at) "
                "VALUES(2,1,2,0,'heat:power_energy','again',0.7,1,0,0,0,0,0)"
            )

    def test_foreign_key(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute(
                "INSERT INTO app_user(id,tenant_id,email,display_name,role,status,created_at,updated_at) "
                "VALUES(99,999,'x@example.com','X',0,0,0,0)"
            )

    # ---------------------------------------------------------------- turn tables

    def _insert_turn_idempotency(self, **overrides):
        row = {
            "id": 1,
            "tenant_id": 1,
            "lesson_session_id": 1,
            "action_id": "act-1",
            "turn_id": "turn-1",
            "action_payload": '{"type":"continue"}',
            "status": 0,
            "final_version": None,
            "result_snapshot": None,
            "created_at": 0,
            "updated_at": 0,
        }
        row.update(overrides)
        self.con.execute(
            "INSERT INTO turn_idempotency("
            "id,tenant_id,lesson_session_id,action_id,turn_id,action_payload,"
            "status,final_version,result_snapshot,created_at,updated_at"
            ") VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            tuple(row.values()),
        )
        return row

    def test_turn_idempotency_dedupe_and_completed_check(self) -> None:
        self._insert_turn_idempotency()
        with self.assertRaises(sqlite3.IntegrityError):
            self._insert_turn_idempotency(
                id=2, turn_id="turn-2", action_id="act-1"
            )
        # completed 必须有 final_version 与回放 snapshot
        with self.assertRaises(sqlite3.IntegrityError):
            self._insert_turn_idempotency(
                id=3, action_id="act-2", turn_id="turn-3", status=1
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self._insert_turn_idempotency(
                id=4, action_id="act-3", turn_id="turn-4", status=1,
                final_version=2,
            )
        self._insert_turn_idempotency(
            id=5, action_id="act-4", turn_id="turn-5", status=1,
            final_version=2, result_snapshot='{"version":2}',
        )
        # failed 可重跑（同 action_id 更新为 running 不被唯一键阻挡）
        self._insert_turn_idempotency(
            id=6, action_id="act-5", turn_id="turn-6", status=2
        )
        self.con.execute(
            "UPDATE turn_idempotency SET status=0, updated_at=1 WHERE id=6"
        )
        # 非法 status
        with self.assertRaises(sqlite3.IntegrityError):
            self._insert_turn_idempotency(
                id=7, action_id="act-6", turn_id="turn-7", status=9
            )

    def test_turn_log_seq_kind_and_identity_checks(self) -> None:
        def insert(**overrides):
            row = {
                "id": 1,
                "tenant_id": 1,
                "lesson_session_id": 1,
                "turn_id": "turn-1",
                "seq": 1,
                "entry_id": "tl_1",
                "prompt_id": None,
                "kind": 0,
                "payload": '{"kind":"explain"}',
                "at_ms": 1000,
                "created_at": 1000,
            }
            row.update(overrides)
            self.con.execute(
                "INSERT INTO turn_log("
                "id,tenant_id,lesson_session_id,turn_id,seq,entry_id,prompt_id,"
                "kind,payload,at_ms,created_at"
                ") VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                tuple(row.values()),
            )

        insert()
        # 同 lesson seq 唯一
        with self.assertRaises(sqlite3.IntegrityError):
            insert(id=2, seq=1, entry_id="tl_2")
        # entry_id 每 lesson 唯一
        with self.assertRaises(sqlite3.IntegrityError):
            insert(id=3, seq=2, entry_id="tl_1")
        # prompt snapshot 用 prompt_id、entry_id 必须为空
        with self.assertRaises(sqlite3.IntegrityError):
            insert(id=4, seq=2, entry_id="tl_x", prompt_id="p_1", kind=6)
        with self.assertRaises(sqlite3.IntegrityError):
            insert(id=5, seq=2, entry_id=None, prompt_id=None, kind=6)
        insert(
            id=6, seq=3, entry_id=None, prompt_id="p_1", kind=6,
            payload='{"kind":"question"}',
        )
        with self.assertRaises(sqlite3.IntegrityError):
            insert(id=7, seq=4, entry_id=None, prompt_id="p_1", kind=6)
        # kind/seq 范围
        with self.assertRaises(sqlite3.IntegrityError):
            insert(id=8, seq=5, entry_id="tl_9", kind=99)
        with self.assertRaises(sqlite3.IntegrityError):
            insert(id=9, seq=0, entry_id="tl_10")
        # FK 到 lesson_session
        with self.assertRaises(sqlite3.IntegrityError):
            insert(id=10, seq=6, entry_id="tl_11", lesson_session_id=999)

    def test_turn_log_is_append_only(self) -> None:
        self.con.execute(
            "INSERT INTO turn_log("
            "id,tenant_id,lesson_session_id,turn_id,seq,entry_id,prompt_id,"
            "kind,payload,at_ms,created_at"
            ") VALUES (1,1,1,'turn-1',1,'tl_1',NULL,0,'{}',1000,1000)"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("UPDATE turn_log SET payload='{}' WHERE id=1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("DELETE FROM turn_log WHERE id=1")

    def test_lesson_session_version_and_seq_counters(self) -> None:
        row = self.con.execute(
            "SELECT version, last_seq FROM lesson_session WHERE id=1"
        ).fetchone()
        self.assertEqual((row[0], row[1]), (0, 0))
        self.con.execute(
            "UPDATE lesson_session SET version=1, last_seq=5 WHERE id=1"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("UPDATE lesson_session SET version=-1 WHERE id=1")
        with self.assertRaises(sqlite3.IntegrityError):
            self.con.execute("UPDATE lesson_session SET last_seq=-1 WHERE id=1")


if __name__ == "__main__":
    unittest.main()
