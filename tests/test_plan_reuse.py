"""T43.3 versioned plan reuse, session pinning, fallback, and withdrawal tests."""
from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.plan_store as plan_store
import app.source_units as su
from api.app import create_app
from api.view import iv_ext
from app.course_import import read_course, stage_course
from app.seed import seed_ch23
from infra.sqlite import open_store
from infra.sqlite.plan_store import ensure_plan_schema
from runtime.teaching.plan_runtime import session_plan
from tests.test_api_bff import (
    ApiTestBase,
    FakeGrader,
    FakePlanner,
    FakeTeacher,
)

ROOT = Path(__file__).resolve().parents[1]
PHYSICS_SRC = ROOT / "data/source/ch23.html"
MATHS_SRC = ROOT / "data/source/new-book/didnt check/Maths/7. financial_maths.html"
BANK = ROOT / "data/bank-review-v3/review.sqlite"


class CountingPlanner(FakePlanner):
    def __init__(self) -> None:
        self.calls = 0

    def plan_segments(self, kp, material, state, strategy):
        self.calls += 1
        return super().plan_segments(kp, material, state, strategy)


def _add_student(db: Path, student_id: int, credits: int = 10, now: int = 1_797_550_000_000) -> None:
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "INSERT OR IGNORE INTO app_user(id,tenant_id,email,display_name,role,status,created_at,updated_at) "
            "VALUES (?,1,?,?,0,0,?,?)",
            (student_id, f"student{student_id}@example.com", f"Student {student_id}", now, now),
        )
        conn.execute(
            "INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) "
            "VALUES (1,?,?,1,?)",
            (student_id, credits, now),
        )


def _client_for_student(app, student_id: int) -> TestClient:
    client = TestClient(app)
    cookie = app.state.service.make_session_cookie(student_id)
    client.cookies.set("ait_session", cookie)
    return client


class SharedPlanServiceTests(ApiTestBase):
    def test_two_students_share_plan_with_isolated_progress_and_zero_model_planning(self) -> None:
        db = self.make_db(credits=10)
        _add_student(db, 3)
        planner = CountingPlanner()
        app = self.make_app(db, planner=planner)
        client2 = TestClient(app)
        self.login(client2)
        client3 = _client_for_student(app, 3)

        opened2 = self.open_lesson(client2)
        lesson2 = opened2["lesson_id"]
        plan2 = opened2["snapshot"]["lesson"]["plan"]
        self.assertEqual(plan2["mode"], "versioned")
        self.assertEqual(plan2["capability"], "structured")
        version2 = plan2["version_id"]

        events = self.turn(client2, lesson2, self.action("start", 1))
        snapshot2 = events[-1]["snapshot"]
        self.assertEqual(snapshot2["prompt"]["kind"], "continue")
        headers = [e["stream"] for e in events if e["type"] == "stream_started"]
        self.assertEqual(len(headers), 1)
        self.assertTrue(headers[0]["segment"]["title"].startswith("Heat and electrical power"))
        self.assertEqual(planner.calls, 0)
        self.assertEqual(len(snapshot2["timeline"]), 1)
        self.assertEqual(snapshot2["timeline"][0]["kind"], "explain")

        opened3 = self.open_lesson(client3)
        self.assertEqual(opened3["lesson_id"], "les_2")
        plan3 = opened3["snapshot"]["lesson"]["plan"]
        self.assertEqual(plan3["version_id"], version2)
        self.assertEqual(plan3["plan_key"], plan2["plan_key"])
        self.assertEqual(opened3["snapshot"]["timeline"], [])
        for kp in opened3["snapshot"]["progress"]["kps"]:
            self.assertEqual(kp["evidence_n"], 0)
        self.assertEqual(planner.calls, 0)

        with closing(sqlite3.connect(db)) as conn:
            plans = conn.execute(
                "SELECT id, is_current FROM lesson_plan_version WHERE chapter_id=1"
            ).fetchall()
            self.assertEqual(len(plans), 1)
            self.assertEqual(plans[0][1], 1)
            sessions = conn.execute(
                "SELECT id, student_id, plan_version_id FROM lesson_session ORDER BY id"
            ).fetchall()
            self.assertEqual([(row[1], row[2]) for row in sessions], [(2, version2), (3, version2)])

    def test_source_change_refreshes_new_lesson_keeps_old_segment_and_rollback_reuses_version(self) -> None:
        db = self.make_db(credits=10)
        for sid in (3, 4):
            _add_student(db, sid)
        planner = CountingPlanner()
        app = self.make_app(db, planner=planner)
        client2 = TestClient(app)
        self.login(client2)
        opened2 = self.open_lesson(client2)
        lesson2 = opened2["lesson_id"]
        v1 = opened2["snapshot"]["lesson"]["plan"]["version_id"]
        self.turn(client2, lesson2, self.action("start", 1))
        self.assertEqual(planner.calls, 0)

        original = su.read_source_structure(PHYSICS_SRC, root=ROOT)
        modified = copy.deepcopy(original)
        heading = next(
            u for u in modified["units"]
            if u["kind"] == "heading" and u["target"] == "heat"
        )
        heading["text"] = "Heat and electrical power revised"
        heading["content"]["level"] = 2
        with closing(sqlite3.connect(db)) as conn:
            result = plan_store.register_chapter_plan(conn, 1, modified)
            self.assertEqual(result["mode"], "structured")
            conn.commit()

        client3 = _client_for_student(app, 3)
        opened3 = self.open_lesson(client3)
        plan3 = opened3["snapshot"]["lesson"]["plan"]
        self.assertEqual(plan3["mode"], "versioned")
        self.assertNotEqual(plan3["version_id"], v1)
        self.assertNotEqual(plan3["structure_sha256"], opened2["snapshot"]["lesson"]["plan"]["structure_sha256"])
        events3 = self.turn(client3, opened3["lesson_id"], self.action("start", 1))
        header3 = next(e["stream"] for e in events3 if e["type"] == "stream_started")
        self.assertTrue(header3["segment"]["title"].startswith("Heat and electrical power revised"))

        # Old session keeps its fixed plan version and old segment title after disconnect.
        state2 = self.state(client2, lesson2)
        self.assertEqual(state2["lesson"]["plan"]["version_id"], v1)
        self.assertEqual(state2["prompt"]["kind"], "continue")
        events2 = self.turn(client2, lesson2, self.action("continue", state2["version"]))
        header2 = next(e["stream"] for e in events2 if e["type"] == "stream_started")
        self.assertTrue(header2["segment"]["title"].startswith("Heat and electrical power (2/2)"))
        self.assertEqual(self.state(client2, lesson2)["lesson"]["plan"]["version_id"], v1)
        self.assertEqual(planner.calls, 0)

        # Rollback to the original textbook structure reuses the original version.
        with closing(sqlite3.connect(db)) as conn:
            restored = plan_store.register_chapter_plan(conn, 1, original)
            conn.commit()
            self.assertEqual(restored["plan_version_id"], v1)
        client4 = _client_for_student(app, 4)
        opened4 = self.open_lesson(client4)
        self.assertEqual(opened4["snapshot"]["lesson"]["plan"]["version_id"], v1)
        with closing(sqlite3.connect(db)) as conn:
            rows = conn.execute(
                "SELECT id, is_current FROM lesson_plan_version WHERE chapter_id=1 ORDER BY id"
            ).fetchall()
            self.assertEqual(len(rows), 2)
            self.assertEqual([row[0] for row in rows if row[1] == 1], [v1])

    def test_restart_resume_keeps_plan_version_and_progress(self) -> None:
        db = self.make_db(credits=10)
        planner = CountingPlanner()
        app1 = create_app(
            str(db),
            teacher=FakeTeacher(),
            grader=FakeGrader(),
            planner=planner,
            now_fn=lambda: self.clock[0],
            ping_interval_s=0.2,
        )
        try:
            client = TestClient(app1)
            self.login(client)
            opened = self.open_lesson(client)
            lesson_id = opened["lesson_id"]
            version = opened["snapshot"]["lesson"]["plan"]["version_id"]
            self.turn(client, lesson_id, self.action("start", 1))
        finally:
            app1.state.service.close()

        app2 = create_app(
            str(db),
            teacher=FakeTeacher(),
            grader=FakeGrader(),
            planner=planner,
            now_fn=lambda: self.clock[0],
            ping_interval_s=0.2,
        )
        self._services.append(app2.state.service)
        client2 = TestClient(app2)
        self.login(client2)
        resumed = self.open_lesson(client2)
        self.assertEqual(resumed["lesson_id"], lesson_id)
        self.assertFalse(resumed["created"])
        self.assertEqual(resumed["snapshot"]["lesson"]["plan"]["version_id"], version)
        self.assertEqual(resumed["snapshot"]["prompt"]["kind"], "continue")
        self.assertEqual(len(resumed["snapshot"]["timeline"]), 1)
        events = self.turn(client2, lesson_id, self.action("continue", resumed["snapshot"]["version"]))
        header = next(e["stream"] for e in events if e["type"] == "stream_started")
        self.assertEqual(header["segment"]["index"], 2)
        self.assertEqual(header["segment"]["total"], 2)
        self.assertEqual(planner.calls, 0)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM lesson_plan_version WHERE chapter_id=1").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM credit_txn WHERE reason=2").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("SELECT plan_version_id FROM lesson_session").fetchone()[0],
                version,
            )

    def test_corrupted_plan_falls_back_to_order_without_extra_charge_or_model(self) -> None:
        db = self.make_db(credits=10)
        planner = CountingPlanner()
        teacher = FakeTeacher()
        teacher.explain_return_text = ""
        app = self.make_app(db, teacher=teacher, planner=planner)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]
        version_id = opened["snapshot"]["lesson"]["plan"]["version_id"]
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute(
                "UPDATE lesson_plan_version SET plan_json='{not-json' WHERE id=?",
                (version_id,),
            )

        events = self.turn(client, lesson_id, self.action("start", 1))
        snapshot = events[-1]["snapshot"]
        header = next(e["stream"] for e in events if e["type"] == "stream_started")
        self.assertEqual(header["segment"]["title"], "按原文顺序阅读")
        self.assertEqual(snapshot["lesson"]["plan"]["mode"], "legacy_limited")
        self.assertEqual(snapshot["lesson"]["plan"]["capability"], "limited")
        self.assertEqual(snapshot["lesson"]["plan"]["reason"], "plan_invalid")
        self.assertEqual(planner.calls, 0)
        self.assertIn("rephrase", [a["id"] for a in snapshot["prompt"]["actions"]])

        teacher.explain_return_text = "完整讲解。"
        retried = self.turn(
            client, lesson_id, self.action("rephrase", snapshot["version"])
        )[-1]["snapshot"]
        self.assertFalse(retried["timeline"][0].get("incomplete"))
        self.assertEqual(len([t for t in retried["timeline"] if t["kind"] == "explain"]), 1)
        self.assertEqual(planner.calls, 0)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 0)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM credit_txn WHERE reason=2").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("SELECT SUM(delta) FROM credit_txn WHERE reason=2").fetchone()[0], -1
            )

    def test_withdrawn_item_is_not_served_after_prepare(self) -> None:
        db = self.make_db(credits=10)
        _add_student(db, 3)
        planner = CountingPlanner()
        app = self.make_app(db, planner=planner)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]
        self.turn(client, lesson_id, self.action("start", 1))
        with closing(sqlite3.connect(db)) as conn:
            rows = conn.execute(
                """SELECT iv.id, i.code FROM item i JOIN item_version iv ON iv.item_id=i.id
                   WHERE i.knowledge_point_id=1 AND i.purpose=1 AND i.status=0
                     AND iv.is_current=1 AND iv.status=4 ORDER BY iv.id"""
            ).fetchall()
        self.assertEqual(len(rows), 2)
        withdrawn_id = int(rows[0][0])
        remaining_id = int(rows[1][0])
        example = self.advance_until(
            client, lesson_id,
            lambda p, _s: isinstance(p, dict) and p.get("kind") == "question" and p.get("stage") == "example",
        )[0]
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute(
                "UPDATE item_version SET status=3, is_current=0 WHERE id=?",
                (withdrawn_id,),
            )
        events = self.turn(client, lesson_id, self.action("skip", example["version"]))
        practice_prompt = events[-1]["snapshot"]["prompt"]
        self.assertEqual(practice_prompt["kind"], "question")
        self.assertEqual(practice_prompt["stage"], "practice")
        self.assertEqual(practice_prompt["question_id"], iv_ext(remaining_id))
        self.assertNotEqual(practice_prompt["question_id"], iv_ext(withdrawn_id))
        self.assertEqual(planner.calls, 0)

        # A fresh session with every practice withdrawn cannot be served any withdrawn item.
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute(
                "UPDATE item_version SET status=3, is_current=0 WHERE id=?",
                (remaining_id,),
            )
        client3 = _client_for_student(app, 3)
        opened3 = self.open_lesson(client3)
        lesson3 = opened3["lesson_id"]
        self.turn(client3, lesson3, self.action("start", 1))
        self.advance_until(
            client3, lesson3,
            lambda p, _s: isinstance(p, dict) and p.get("kind") == "question" and p.get("stage") == "example",
        )
        snapshot3 = self.state(client3, lesson3)
        events3 = self.turn(client3, lesson3, self.action("skip", snapshot3["version"]))
        final_prompt = events3[-1]["snapshot"]["prompt"]
        if isinstance(final_prompt, dict) and final_prompt.get("kind") == "question":
            self.assertNotIn(final_prompt.get("question_id"), {iv_ext(withdrawn_id), iv_ext(remaining_id)})

    def test_example_withdrawn_after_prepare_is_not_served(self) -> None:
        db = self.make_db(credits=10)
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]
        self.turn(client, lesson_id, self.action("start", 1))
        with closing(sqlite3.connect(db)) as conn, conn:
            ex = conn.execute(
                """SELECT iv.id FROM item i JOIN item_version iv ON iv.item_id=i.id
                   WHERE i.knowledge_point_id=1 AND i.purpose=0 AND i.status=0
                     AND iv.is_current=1 AND iv.status=4"""
            ).fetchone()
            self.assertIsNotNone(ex)
            conn.execute("UPDATE item_version SET status=3, is_current=0 WHERE id=?", (ex[0],))
        prompt = self.state(client, lesson_id)["prompt"]
        for _ in range(5):
            if not (isinstance(prompt, dict) and prompt.get("kind") == "continue"):
                break
            events = self.turn(
                client, lesson_id, self.action("continue", self.state(client, lesson_id)["version"])
            )
            prompt = events[-1]["snapshot"]["prompt"]
        # It reaches practice or summary safely, without the withdrawn example.
        self.assertFalse(
            isinstance(prompt, dict)
            and prompt.get("kind") == "question"
            and prompt.get("stage") == "example"
        )
        self.assertIn(prompt["kind"] if isinstance(prompt, dict) else None, {"question", "summary"})

    def test_legacy_limited_without_structure_marks_capability_and_keeps_old_path(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self._dirs.append(directory)
        db = Path(directory.name) / "legacy.sqlite"
        seed_ch23(db, register_plan=False)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute(
                "INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) "
                "VALUES (1,2,10,1,0)"
            )
        planner = CountingPlanner()
        app = self.make_app(db, planner=planner)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        plan = opened["snapshot"]["lesson"]["plan"]
        self.assertEqual(plan["mode"], "legacy_limited")
        self.assertEqual(plan["capability"], "limited")
        self.assertEqual(plan["reason"], "no_versioned_plan")
        events = self.turn(client, opened["lesson_id"], self.action("start", 1))
        self.assertIsInstance(events[-1]["snapshot"]["prompt"], dict)
        header = next(e["stream"] for e in events if e["type"] == "stream_started")
        self.assertEqual(header["segment"]["title"], "按原文顺序阅读")
        self.assertEqual(planner.calls, 0)

        # New structure registration makes new lessons structured while the old
        # active session stays legacy-limited (old snapshot read path).
        with closing(sqlite3.connect(db)) as conn:
            info = plan_store.register_chapter_plan(
                conn, 1, su.read_source_structure(PHYSICS_SRC, root=ROOT),
            )
            conn.commit()
        self.assertEqual(info["mode"], "structured")
        self.assertEqual(self.state(client, opened["lesson_id"])["lesson"]["plan"]["mode"], "legacy_limited")
        _add_student(db, 3)
        client3 = _client_for_student(app, 3)
        opened3 = self.open_lesson(client3)
        self.assertEqual(opened3["snapshot"]["lesson"]["plan"]["mode"], "versioned")


class PlanStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "plan.sqlite"
        seed_ch23(self.db)
        self.conn = sqlite3.connect(self.db, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.addCleanup(self.conn.close)

    def test_plan_key_inputs_hit_new_versions_and_rollback(self) -> None:
        base = plan_store.ensure_current_plan(self.conn, 1)
        self.assertIsNotNone(base)
        base_id = int(base["id"])
        again = plan_store.ensure_current_plan(self.conn, 1)
        self.assertEqual(int(again["id"]), base_id)

        zh = plan_store.ensure_current_plan(self.conn, 1, language="zh")
        self.assertNotEqual(int(zh["id"]), base_id)
        self.assertEqual(zh["language"], "zh")
        rules = plan_store.ensure_current_plan(self.conn, 1, rules_version="rules-v2")
        self.assertNotEqual(int(rules["id"]), base_id)
        asset = plan_store.ensure_current_plan(self.conn, 1, asset_version="asset-v2")
        self.assertNotEqual(int(asset["id"]), base_id)
        # Repeating the same inputs is a cache hit (one row, same id, no rebuild).
        count_before = self.conn.execute("SELECT COUNT(*) FROM lesson_plan_version").fetchone()[0]
        with patch("app.plan_store.build_default_plan", side_effect=AssertionError("must not rebuild")):
            hit = plan_store.ensure_current_plan(self.conn, 1, asset_version="asset-v2")
            self.assertEqual(int(hit["id"]), int(asset["id"]))
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM lesson_plan_version").fetchone()[0],
            count_before,
        )
        # Reverting inputs promotes the old version instead of creating a new row.
        rolled = plan_store.ensure_current_plan(self.conn, 1)
        self.assertEqual(int(rolled["id"]), base_id)
        rows = self.conn.execute(
            "SELECT id, is_current FROM lesson_plan_version WHERE chapter_id=1 ORDER BY id"
        ).fetchall()
        self.assertEqual(len(rows), 4)
        self.assertEqual([int(r["id"]) for r in rows if int(r["is_current"]) == 1], [base_id])

    def test_concurrent_first_build_creates_one_version_and_builds_once(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        db = Path(directory.name) / "concurrent.sqlite"
        seed_ch23(db, register_plan=False)
        with closing(sqlite3.connect(db)) as conn:
            structure = su.read_source_structure(PHYSICS_SRC, root=ROOT)
            plan_store.register_chapter_plan(conn, 1, structure, build=False)
            conn.commit()
            initial_versions = conn.execute(
                "SELECT COUNT(*) FROM lesson_plan_version WHERE chapter_id=1"
            ).fetchone()[0]
        self.assertEqual(initial_versions, 0)

        real_build = plan_store.build_default_plan
        calls: list[int] = []
        lock = threading.Lock()

        def counted(*args, **kwargs):
            with lock:
                calls.append(1)
            return real_build(*args, **kwargs)

        barrier = threading.Barrier(4)

        def worker(_index: int):
            conn = sqlite3.connect(db, timeout=30)
            try:
                barrier.wait(timeout=10)
                row = plan_store.ensure_current_plan(
                    conn, 1, rules_version="concurrent-v1", language="en",
                    asset_version="a0", now_ms=int(time.time() * 1000),
                )
                return int(row["id"])
            finally:
                conn.close()

        with patch("app.plan_store.build_default_plan", side_effect=counted):
            with ThreadPoolExecutor(max_workers=4) as pool:
                ids = list(pool.map(worker, range(4)))
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(len(calls), 1)
        with closing(sqlite3.connect(db)) as conn:
            rows = conn.execute(
                "SELECT id, is_current FROM lesson_plan_version WHERE chapter_id=1"
            ).fetchall()
            self.assertEqual([tuple(r) for r in rows], [(ids[0], 1)])

    def test_ensure_plan_schema_upgrades_old_schema_without_touching_rows(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        old_db = Path(directory.name) / "old.sqlite"
        with closing(sqlite3.connect(old_db)) as conn:
            conn.executescript((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
            conn.execute(
                "INSERT INTO tenant(id,code,name,status,created_at,updated_at) VALUES(1,'t','T',0,0,0)"
            )
            conn.execute(
                "INSERT INTO app_user(id,tenant_id,email,display_name,role,status,created_at,updated_at) "
                "VALUES(2,1,'s@example.com','S',0,0,0,0)"
            )
            conn.execute(
                "INSERT INTO subject(id,code,name,status,created_at,updated_at) VALUES(1,'physics','Physics',0,0,0)"
            )
            conn.execute(
                "INSERT INTO chapter(id,subject_id,code,title,rel_path,ordinal,status,created_at,updated_at) "
                "VALUES(1,1,'old','Old','old.html',1,1,0,0)"
            )
            conn.execute(
                "INSERT INTO lesson_product(id,code,kind,duration_s,max_chapters,credit_cost,price_cents,currency,status,created_at,updated_at) "
                "VALUES(1,'single_40min',1,2400,1,1,499,'EUR',0,0,0)"
            )
            conn.execute(
                "INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,started_at,ends_at,time_budget_s,remaining_s,credits_charged,created_at,updated_at) "
                "VALUES(7,1,2,1,1,3,0,1,2400,0,1,0,0)"
            )
            conn.commit()
            ensure_plan_schema(conn)
            ensure_plan_schema(conn)  # idempotent
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"source_structure_snapshot", "lesson_plan_version"} <= tables)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(lesson_session)")}
            self.assertIn("plan_version_id", cols)
            row = conn.execute(
                "SELECT id, status, plan_version_id FROM lesson_session WHERE id=7"
            ).fetchone()
            self.assertEqual(tuple(row), (7, 3, None))
            self.assertEqual(
                conn.execute("SELECT capacity FROM (SELECT 1 AS capacity)").fetchone()[0], 1
            )
            self.assertIsNone(plan_store.load_session_plan(conn, 7))


class PlanRuntimeTests(unittest.TestCase):
    def test_figure_assets_align_by_full_target_order_not_selected_subset(self) -> None:
        structure = {
            "schema": "source-units-v1",
            "status": "ok",
            "source": {"path": "demo.html", "sha256": "s"},
            "units": [
                {"unit_id": "fig-question", "kind": "figure", "role": "content",
                 "visibility": "student", "target": "demo", "order": 3,
                 "text": "Question figure", "content": {"available": True}},
                {"unit_id": "fig-teaching", "kind": "figure", "role": "content",
                 "visibility": "student", "target": "demo", "order": 7,
                 "text": "Teaching figure", "content": {"available": True}},
            ],
            "diagnostics": [],
        }
        plan = {
            "schema": "source-plan-v1", "rules_version": "default-plan-v1",
            "status": "ok", "source": structure["source"], "diagnostics": [],
            "targets": [{
                "target": "demo", "title": "Demo",
                "segments": [{
                    "segment_id": "demo:seg:1", "target": "demo", "order": 1,
                    "title": "Teaching", "display_intent": "figure",
                    "main_units": ["fig-teaching"], "context_units": [],
                    "assets": [{"unit_id": "fig-teaching"}],
                }],
            }],
        }
        plan_row = {
            "id": 1, "plan_key": "k", "rules_version": "r", "language": "en",
            "source_sha256": "s", "structure_sha256": "t", "asset_version": "a",
            "plan": plan, "structure": structure,
        }
        visuals_rows = [
            {"id": 10, "ordinal": 1, "kind": 0, "path": "assets/question.svg",
             "description": "Question figure"},
            {"id": 11, "ordinal": 2, "kind": 0, "path": "assets/teaching.svg",
             "description": "Teaching figure"},
        ]

        class ContentRepo:
            def visuals(self, kp_id):
                return visuals_rows

        class FakeRepos:
            content = ContentRepo()

        projected = session_plan(
            plan_row, {"id": 1, "anchor": "demo"}, repos=FakeRepos(), strategy=0, cycle=0,
        )
        self.assertEqual(len(projected["visuals"]), 1)
        self.assertEqual(projected["visuals"][0]["path"], "assets/teaching.svg")
        self.assertEqual(projected["visuals"][0]["id"], 11)
        self.assertEqual(projected["visuals"][0]["block_id"], 7)


@unittest.skipUnless(BANK.exists(), "requires the local V3 review snapshot")
class TwoSubjectPlanTests(ApiTestBase):
    def test_maths_staged_course_gets_its_own_versioned_plan(self) -> None:
        plan = json.loads((ROOT / "data/pilots/financial-maths.json").read_text())
        bundle = read_course(BANK, plan)
        db = self.make_db(credits=10)
        with closing(sqlite3.connect(db)) as conn:
            conn.row_factory = sqlite3.Row
            report = stage_course(conn, bundle)
            cid = report["chapter_id"]
            self.assertEqual(report["plan"]["mode"], "structured")
            self.assertIsNotNone(report["plan_version_id"])
            with conn:
                conn.execute("UPDATE chapter SET status=1 WHERE id=?", (cid,))
                conn.executemany(
                    "UPDATE item_version SET status=4,is_current=1 WHERE id=?",
                    [(i,) for i in report["preview_versions"]],
                )
        planner = CountingPlanner()
        app = self.make_app(db, planner=planner)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client, plan["chapter_id"])
        plan_view = opened["snapshot"]["lesson"]["plan"]
        self.assertEqual(plan_view["mode"], "versioned")
        self.assertEqual(plan_view["capability"], "structured")
        lesson_id = opened["lesson_id"]
        events = self.turn(client, lesson_id, self.action("start", 1))
        header = next(e for e in events if e["type"] == "stream_started")["stream"]
        self.assertTrue(header["segment"]["title"])
        self.assertEqual(planner.calls, 0)
        with closing(sqlite3.connect(db)) as conn:
            physics_plan = conn.execute(
                "SELECT id FROM lesson_plan_version WHERE chapter_id=1 AND is_current=1"
            ).fetchone()
            maths_plan = conn.execute(
                "SELECT id FROM lesson_plan_version WHERE chapter_id=? AND is_current=1", (cid,)
            ).fetchone()
            self.assertIsNotNone(physics_plan)
            self.assertIsNotNone(maths_plan)
            self.assertNotEqual(physics_plan[0], maths_plan[0])


if __name__ == "__main__":
    unittest.main()
