"""API/BFF 契约与集成测试（离线确定性，FastAPI TestClient + 临时 SQLite）。"""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import time
import unittest
import uuid
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient

from api.app import create_app
from api.view import SnapshotBuilder
from app.seed import CHAPTER_CODE, seed_ch23
from runtime.teaching.contracts import Explanation, GradeResult

BASE_NOW = 1_797_550_000_000
_TEMPLATE_DIR: tempfile.TemporaryDirectory | None = None
_TEMPLATE_DB: Path | None = None


def template_db() -> Path:
    global _TEMPLATE_DIR, _TEMPLATE_DB
    if _TEMPLATE_DB is None:
        _TEMPLATE_DIR = tempfile.TemporaryDirectory()
        _TEMPLATE_DB = Path(_TEMPLATE_DIR.name) / "template.sqlite"
        seed_ch23(_TEMPLATE_DB)
    return _TEMPLATE_DB


class FakeTeacher:
    def __init__(self) -> None:
        self.explain_chunks = ["讲解第一段。", "讲解第二段。"]
        self.explain_return_text: str | None = None
        self.answer_chunks = ["回答第一段。", "回答第二段。"]
        self.answer_return_text: str | None = None
        self.feedback_text = "老师反馈：继续加油。"
        self.hints: dict[int, str] = {}
        self.gate: Any = None
        self.started: Any = None
        self.on_answer_stream = None
        self.on_explain_stream = None
        self.calls: list[str] = []

    def explain(self, kp, material, state, strategy):
        text = "".join(self.explain_chunks)
        return Explanation(text=text, strategy=strategy)

    def explain_stream(self, kp, material, state, strategy, on_chunk):
        self.calls.append("explain_stream")
        if self.on_explain_stream:
            self.on_explain_stream()
        if self.started is not None:
            self.started.set()
        if self.gate is not None:
            self.gate.wait(5)
        chunks = list(self.explain_chunks)
        for chunk in chunks:
            on_chunk(chunk)
        text = (
            self.explain_return_text
            if self.explain_return_text is not None
            else "".join(chunks)
        )
        return Explanation(text=text, strategy=strategy)

    def feedback(self, item, submitted, result, *, trace_id=None):
        self.calls.append("feedback")
        return self.feedback_text

    def answer(self, question, kp, material, state):
        return "".join(self.answer_chunks)

    def answer_stream(self, question, kp, material, state, on_chunk):
        self.calls.append("answer_stream")
        if self.on_answer_stream:
            self.on_answer_stream()
        chunks = list(self.answer_chunks)
        for chunk in chunks:
            on_chunk(chunk)
        text = (
            self.answer_return_text
            if self.answer_return_text is not None
            else "".join(chunks)
        )
        return text

    def hint(self, item, kp, material, state, hint_level):
        self.calls.append("hint")
        if hint_level in self.hints:
            return self.hints[hint_level]
        return f"这是第 {hint_level} 级提示。"


class FakePlanner:
    def plan_segments(self, kp, material, state, strategy):
        blocks = material.get("blocks") or []
        if not blocks:
            return [{"segment_id": "seg:0", "title": "第 1 段", "goal": "g", "block_ids": []}]
        groups_count = max(1, (len(blocks) + 2) // 3)
        groups_count = min(groups_count, 4)
        size = (len(blocks) + groups_count - 1) // groups_count
        segments = []
        for index in range(groups_count):
            group = blocks[index * size : (index + 1) * size]
            if not group:
                continue
            segments.append(
                {
                    "segment_id": f"seg:{index}",
                    "title": f"第 {index + 1} 段",
                    "goal": f"目标 {index + 1}",
                    "block_ids": [int(block["id"]) for block in group],
                }
            )
        return segments


class FakeGrader:
    def __init__(
        self,
        verdict: int = 1,
        score: float | None = 1.0,
        detail: str = "全部正确",
    ) -> None:
        self.verdict = verdict
        self.score = score
        self.detail = detail
        self.calls: list[dict[str, Any]] = []
        self.results: list[GradeResult] = []

    def __call__(self, item, submitted, *, trace_id=None):
        self.calls.append(
            {
                "item_version_id": item.get("item_version_id"),
                "submitted": submitted,
                "trace_id": trace_id,
            }
        )
        if self.results:
            return self.results.pop(0)
        return GradeResult(
            verdict=self.verdict, score=self.score, detail=self.detail
        )


class FailingGraph:
    """包装真实编译图，在指定 stream 调用上抛错（可先吐一条 custom chunk）。"""

    def __init__(self, inner: Any, control: dict[str, Any]) -> None:
        self.inner = inner
        self.control = control

    def get_state(self, config):
        return self.inner.get_state(config)

    def stream(self, graph_input, config=None, stream_mode=None, **kwargs):
        counter = self.control.get("stream_calls", 0) + 1
        self.control["stream_calls"] = counter
        if counter in self.control.get("fail_calls", set()):
            if self.control.get("emit_chunk_before_fail"):
                yield (
                    "custom",
                    {
                        "type": "explain_chunk",
                        "node": "explain_kp",
                        "segment_index": 0,
                        "segment_id": "seg:0",
                        "text": "半截讲解",
                    },
                )
            raise RuntimeError("injected graph failure")
        yield from self.inner.stream(
            graph_input, config=config, stream_mode=stream_mode, **kwargs
        )


class ApiTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._dirs: list[tempfile.TemporaryDirectory] = []
        self._services: list[Any] = []
        self.clock = [BASE_NOW]

    def tearDown(self) -> None:
        for service in self._services:
            service.close()
        for directory in self._dirs:
            directory.cleanup()

    def make_db(self, credits: int = 10) -> Path:
        directory = tempfile.TemporaryDirectory()
        self._dirs.append(directory)
        db = Path(directory.name) / "ch23.sqlite"
        shutil.copyfile(template_db(), db)
        if credits:
            conn = sqlite3.connect(db)
            conn.execute(
                "INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) "
                "VALUES (1, 2, ?, 1, ?)",
                (credits, self.clock[0]),
            )
            conn.commit()
            conn.close()
        return db

    def make_app(
        self,
        db: Path,
        *,
        teacher: Any = None,
        grader: Any = None,
        planner: Any = None,
        graph_builder: Any = None,
        trace_path: Path | None = None,
    ):
        teacher = teacher or FakeTeacher()
        grader = grader or FakeGrader()
        planner = planner or FakePlanner()
        kwargs: dict[str, Any] = {
            "teacher": teacher,
            "grader": grader,
            "planner": planner,
            "now_fn": lambda: self.clock[0],
            "ping_interval_s": 0.2,
        }
        if graph_builder is not None:
            kwargs["graph_builder"] = graph_builder
        if trace_path is not None:
            kwargs["trace_path"] = str(trace_path)
        app = create_app(str(db), **kwargs)
        self._services.append(app.state.service)
        return app

    def login(self, client: TestClient) -> None:
        response = client.post("/api/auth/dev-login", json={})
        self.assertEqual(response.status_code, 200, response.text)

    def open_lesson(self, client: TestClient, chapter_id: str = "ch23") -> dict[str, Any]:
        response = client.post("/api/lessons", json={"chapter_id": chapter_id})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def parse_sse(self, text: str) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for block in text.replace("\r\n", "\n").strip().split("\n\n"):
            if not block.strip():
                continue
            lines = block.splitlines()
            if all(line.startswith(":") for line in lines if line):
                continue
            frame: dict[str, Any] = {}
            data_line = None
            for line in lines:
                if line.startswith("id: "):
                    frame["id"] = line[4:]
                elif line.startswith("event: "):
                    frame["event"] = line[7:]
                elif line.startswith("data: "):
                    data_line = line[6:]
            if data_line is None:
                continue
            event = json.loads(data_line)
            self.assertEqual(event["type"], frame.get("event"))
            self.assertEqual(str(event["seq"]), frame.get("id"))
            events.append(event)
        return events

    def turn(
        self,
        client: TestClient,
        lesson_id: str,
        action: dict[str, Any],
        *,
        expected_status: int = 200,
    ):
        response = client.post(
            f"/api/lessons/{lesson_id}/turn", json={"action": action}
        )
        if expected_status != 200:
            self.assertEqual(
                response.status_code,
                expected_status,
                response.text,
            )
            return response
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("text/event-stream", response.headers.get("content-type", ""))
        events = self.parse_sse(response.text)
        self.assertTrue(events)
        self.assert_monotonic_seq(events)
        return events

    def assert_monotonic_seq(self, events: list[dict[str, Any]]) -> None:
        seqs = [event["seq"] for event in events]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(seqs), len(set(seqs)))
        for event in events:
            self.assertEqual(event["type"], event.get("type"))
            self.assertIn("turn_id", event)
            self.assertIn("at_ms", event)

    def state(self, client: TestClient, lesson_id: str) -> dict[str, Any]:
        response = client.get(f"/api/lessons/{lesson_id}/state")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def action(self, action_type: str, expected_version: int, **extra: Any) -> dict[str, Any]:
        payload = {
            "type": action_type,
            "action_id": str(uuid.uuid4()),
            "expected_version": expected_version,
        }
        payload.update(extra)
        return payload

    def advance_until(
        self,
        client: TestClient,
        lesson_id: str,
        predicate,
        *,
        max_turns: int = 25,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        last_events: list[dict[str, Any]] = []
        for _ in range(max_turns):
            snapshot = self.state(client, lesson_id)
            prompt = snapshot.get("prompt")
            if prompt is not None and predicate(prompt, snapshot):
                return snapshot, last_events
            if prompt is None:
                action = self.action("start", snapshot["version"])
            elif prompt["kind"] == "continue":
                action = self.action("continue", snapshot["version"])
            elif (
                prompt.get("kind") == "question"
                and prompt.get("stage") == "example"
            ):
                action = self.action("skip", snapshot["version"])
            else:
                self.fail(f"无法自动推进到目标 prompt：{prompt}")
            last_events = self.turn(client, lesson_id, action)
        self.fail("advance_until 超过最大轮数")

    def assert_valid_snapshot(self, snapshot: dict[str, Any], lesson_id: str) -> None:
        required = {
            "lesson_id", "status", "version", "server_time_ms", "chapter",
            "lesson", "progress", "prompt", "timeline", "deadlines",
            "in_progress_turn_id",
        }
        self.assertTrue(required.issubset(snapshot.keys()))
        self.assertEqual(snapshot["lesson_id"], lesson_id)
        self.assertIn(snapshot["status"], ("active", "ended", "expired"))
        self.assertEqual(snapshot["lesson"]["status"], snapshot["status"])
        self.assertEqual(snapshot["chapter"]["id"], CHAPTER_CODE)
        self.assertEqual(snapshot["chapter"]["title"], "Heating Effect of an Electric Current")
        kps = snapshot["progress"]["kps"]
        self.assertEqual(len(kps), 9)
        self.assertEqual([kp["ordinal"] for kp in kps], list(range(1, 10)))
        for kp in kps:
            self.assertTrue(kp["id"].startswith("kp_"))
            self.assertIn(kp["status"], ("pending", "current", "passed", "abandoned"))
            self.assertIn(kp["assessment_mode"], ("evidence", "explanation_only"))
            self.assertIsInstance(kp["mastery"], float)
            self.assertIsInstance(kp["threshold"], float)
            self.assertIsInstance(kp["evidence_n"], int)
        self.assertTrue(snapshot["deadlines"])
        for entry in snapshot["timeline"]:
            self.assertIn(entry["kind"], ("explain", "followup", "example", "practice", "review", "summary"))
            self.assertIn("id", entry)
            self.assertIn("at_ms", entry)
        if snapshot["status"] == "ended":
            self.assertEqual(snapshot["prompt"]["kind"], "summary")
        if snapshot["status"] == "active":
            self.assertTrue(
                any(item["kind"] == "lesson" for item in snapshot["deadlines"])
            )
        prompt = snapshot["prompt"]
        if isinstance(prompt, dict) and prompt.get("stage") == "review":
            review_deadlines = [
                item["at_ms"] for item in snapshot["deadlines"] if item["kind"] == "review"
            ]
            self.assertEqual(len(review_deadlines), 1)
            if prompt["kind"] == "question":
                self.assertEqual(prompt["deadline"]["at_ms"], review_deadlines[0])
        else:
            self.assertFalse(
                any(item["kind"] == "review" for item in snapshot["deadlines"])
            )


# ---------------------------------------------------------------------------
# 认证 / Origin
# ---------------------------------------------------------------------------

class AuthApiTest(ApiTestBase):
    def test_cookie_login_me_logout_and_401(self) -> None:
        app = self.make_app(self.make_db())
        client = TestClient(app)
        response = client.get("/api/me")
        self.assertEqual(response.status_code, 401)
        body = response.json()
        self.assertEqual(body["error"]["code"], "unauthorized")
        self.assertFalse(body["error"]["retryable"])

        login = client.post("/api/auth/dev-login", json={})
        self.assertEqual(login.status_code, 200)
        me = login.json()
        self.assertEqual(me["student_id"], "2")
        self.assertTrue(me["display_name"])
        cookie_header = login.headers.get("set-cookie", "")
        self.assertIn("HttpOnly", cookie_header)
        self.assertIn("samesite=lax", cookie_header.lower())

        me_resp = client.get("/api/me")
        self.assertEqual(me_resp.status_code, 200)
        self.assertEqual(me_resp.json(), me)

        logout = client.post("/api/auth/logout")
        self.assertIn(logout.status_code, (200, 204))
        self.assertEqual(client.get("/api/me").status_code, 401)
        self.assertEqual(client.post("/api/lessons", json={}).status_code, 401)

    def test_bad_cookie_and_missing_auth(self) -> None:
        app = self.make_app(self.make_db())
        client = TestClient(app)
        client.cookies.set("ait_session", "garbage")
        response = client.get("/api/me")
        self.assertEqual(response.status_code, 401)
        response = client.get("/api/lessons/les_1/state")
        self.assertEqual(response.status_code, 401)
        response = client.post(
            "/api/lessons/les_1/turn",
            json={"action": {"type": "start", "action_id": "x", "expected_version": 1}},
        )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "unauthorized")

    def test_origin_and_referer_validation(self) -> None:
        app = self.make_app(self.make_db())
        client = TestClient(app)
        self.login(client)
        bad = client.post(
            "/api/lessons",
            json={},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(bad.status_code, 403)
        self.assertEqual(bad.json()["error"]["code"], "forbidden")
        bad_ref = client.post(
            "/api/lessons",
            json={},
            headers={"Referer": "http://evil.example/page"},
        )
        self.assertEqual(bad_ref.status_code, 403)

        good = client.post(
            "/api/lessons",
            json={},
            headers={"Origin": "http://localhost:5173"},
        )
        self.assertEqual(good.status_code, 200)
        lesson_id = good.json()["lesson_id"]
        # turn 也走 Origin 校验
        bad_turn = client.post(
            f"/api/lessons/{lesson_id}/turn",
            json={"action": self.action("start", 1)},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(bad_turn.status_code, 403)
        self.assertEqual(bad_turn.json()["error"]["code"], "forbidden")

        replay = client.post(
            "/api/lessons",
            json={},
            headers={"Referer": "http://127.0.0.1:5173/index.html"},
        )
        self.assertEqual(replay.status_code, 200)
        self.assertFalse(replay.json()["created"])

        dev_bad = TestClient(app).post(
            "/api/auth/dev-login",
            json={},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(dev_bad.status_code, 403)

    def test_trace_endpoint(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self._dirs.append(directory)
        trace_file = Path(directory.name) / "trace.jsonl"
        trace_file.write_text(
            "\n".join(
                [
                    json.dumps({"a": 1}),
                    "not-json",
                    json.dumps({"a": 2}),
                    json.dumps({"a": 3}),
                ]
            ),
            encoding="utf-8",
        )
        app = self.make_app(self.make_db(), trace_path=trace_file)
        client = TestClient(app)
        self.assertEqual(client.get("/api/trace").status_code, 401)
        self.login(client)
        response = client.get("/api/trace?n=2")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{"a": 2}, {"a": 3}])


# ---------------------------------------------------------------------------
# POST /api/lessons
# ---------------------------------------------------------------------------

class OpenLessonApiTest(ApiTestBase):
    def test_open_lesson_charge_seed_and_snapshot_v1(self) -> None:
        db = self.make_db(credits=2)
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        data = self.open_lesson(client)
        self.assertTrue(data["created"])
        lesson_id = data["lesson_id"]
        snapshot = data["snapshot"]
        self.assert_valid_snapshot(snapshot, lesson_id)
        self.assertEqual(snapshot["version"], 1)
        self.assertIsNone(snapshot["prompt"])
        self.assertEqual(snapshot["timeline"], [])
        self.assertIsNone(snapshot["in_progress_turn_id"])
        self.assertEqual(snapshot["progress"]["current_kp_id"], "kp_1")
        self.assertEqual(snapshot["progress"]["kps"][0]["status"], "current")
        self.assertEqual(snapshot["progress"]["kps"][1]["status"], "pending")
        self.assertFalse(snapshot["progress"]["chapter_complete"])
        self.assertEqual(snapshot["deadlines"][0]["kind"], "lesson")
        self.assertEqual(snapshot["lesson"]["ends_at_ms"] - snapshot["lesson"]["started_at_ms"], 2400 * 1000)
        self.assertEqual(len(snapshot["deadlines"]), 1)

        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        session = dict(conn.execute("SELECT * FROM lesson_session").fetchone())
        self.assertEqual(session["status"], 1)
        self.assertEqual(session["version"], 1)
        self.assertEqual(session["last_seq"], 0)
        self.assertEqual(session["credits_charged"], 1)
        self.assertEqual(session["time_budget_s"], 2400)
        self.assertEqual(session["ended_reason"], None)
        product = conn.execute(
            "SELECT code, duration_s FROM lesson_product WHERE id=?",
            (session["product_id"],),
        ).fetchone()
        self.assertEqual(product["code"], "single_40min")
        txns = conn.execute("SELECT * FROM credit_txn WHERE lesson_session_id=?", (session["id"],)).fetchall()
        self.assertEqual(len(txns), 1)
        self.assertEqual(txns[0]["delta"], -1)
        self.assertEqual(txns[0]["reason"], 2)
        events = conn.execute(
            "SELECT name FROM event WHERE lesson_session_id=? ORDER BY name", (session["id"],)
        ).fetchall()
        self.assertEqual({row["name"] for row in events}, {3, 4})
        progress = conn.execute(
            "SELECT kp_id, status FROM kp_progress WHERE student_id=2 ORDER BY kp_id"
        ).fetchall()
        self.assertEqual(len(progress), 9)
        self.assertEqual([row["status"] for row in progress].count(1), 1)
        self.assertEqual([row["status"] for row in progress].count(0), 8)
        self.assertEqual(int(conn.execute("SELECT SUM(delta) FROM credit_txn WHERE student_id=2").fetchone()[0]), 1)
        conn.close()

        # active 复用：不扣费、不新建
        reuse = self.open_lesson(client)
        self.assertFalse(reuse["created"])
        self.assertEqual(reuse["lesson_id"], lesson_id)
        self.assertEqual(reuse["snapshot"]["version"], 1)
        conn = sqlite3.connect(db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM lesson_session").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM credit_txn WHERE reason=2").fetchone()[0], 1)
        conn.close()

    def test_overdue_active_reuse_returns_active_with_past_deadline(self) -> None:
        db = self.make_db(credits=2)
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        first = self.open_lesson(client)
        lesson_id = first["lesson_id"]
        ends_at = first["snapshot"]["lesson"]["ends_at_ms"]
        self.clock[0] = ends_at + 120_000  # 超过 60s grace

        reuse = self.open_lesson(client)
        self.assertFalse(reuse["created"])
        self.assertEqual(reuse["lesson_id"], lesson_id)
        snap = reuse["snapshot"]
        self.assertEqual(snap["status"], "active")
        self.assertEqual(snap["version"], 1)
        lesson_deadline = [d for d in snap["deadlines"] if d["kind"] == "lesson"][0]
        self.assertEqual(lesson_deadline["at_ms"], ends_at)
        self.assertLess(lesson_deadline["at_ms"], snap["server_time_ms"])

        state = self.state(client, lesson_id)
        self.assertEqual(state["status"], "active")
        self.assertLess(state["deadlines"][0]["at_ms"], state["server_time_ms"])
        conn = sqlite3.connect(db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM credit_txn WHERE reason=2").fetchone()[0], 1)
        conn.close()

    def test_insufficient_credit(self) -> None:
        db = self.make_db(credits=0)
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        response = client.post("/api/lessons", json={"chapter_id": "ch23"})
        self.assertEqual(response.status_code, 402)
        error = response.json()["error"]
        self.assertEqual(error["code"], "insufficient_credit")
        self.assertFalse(error["retryable"])
        conn = sqlite3.connect(db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM lesson_session").fetchone()[0], 0)
        conn.close()

    def _seed_all_progress(self, db: Path, statuses: dict[int, int]) -> None:
        conn = sqlite3.connect(db)
        now = self.clock[0]
        kps = [row[0] for row in conn.execute(
            "SELECT id FROM knowledge_point WHERE is_teachable=1 ORDER BY ordinal"
        )]
        for kp_id in kps:
            conn.execute(
                "INSERT INTO kp_progress(tenant_id,student_id,chapter_id,kp_id,status,level,evidence_n,updated_at) "
                "VALUES (1,2,1,?,?,?,?,?)",
                (kp_id, statuses.get(kp_id, 2), 1.0 if statuses.get(kp_id, 2) == 2 else 0.0, 1, now),
            )
        conn.commit()
        conn.close()

    def test_chapter_complete_and_chapter_not_available(self) -> None:
        db = self.make_db(credits=2)
        self._seed_all_progress(db, {})
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        response = client.post("/api/lessons", json={})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "chapter_complete")

        db2 = self.make_db(credits=2)
        self._seed_all_progress(db2, {1: 2, 2: 3})
        app2 = self.make_app(db2)
        client2 = TestClient(app2)
        self.login(client2)
        response = client2.post("/api/lessons", json={})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "chapter_not_available")

        db3 = self.make_db(credits=2)
        conn = sqlite3.connect(db3)
        conn.execute(
            "UPDATE knowledge_point SET is_teachable=0, is_required=0, assessment_mode=1, min_evidence=0"
        )
        conn.commit()
        conn.close()
        app3 = self.make_app(db3)
        client3 = TestClient(app3)
        self.login(client3)
        response = client3.post("/api/lessons", json={})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "chapter_not_available")

    def test_resume_wins_and_stale_resume_cannot_charge(self):
        db = self.make_db(credits=1)
        client = TestClient(self.make_app(db))
        self.login(client)
        self.assertEqual(client.post("/api/lessons", json={"resume_only": True}).status_code, 409)
        for bad in ({"remedial": "true"}, {"resume_only": 1},
                    {"remedial": True, "resume_only": True}):
            self.assertEqual(client.post("/api/lessons", json=bad).status_code, 400)
        lesson = self.open_lesson(client)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE kp_progress SET status=3 WHERE kp_id=2")
        chapter = client.get("/api/chapters").json()["chapters"][0]
        self.assertEqual(chapter["status"], "active")
        self.assertEqual(chapter["next"], {"kind": "resume", "targets": [], "credit_cost": 0})
        for payload in ({"resume_only": True}, {}, {"remedial": True}):
            res = client.post("/api/lessons", json=payload).json()
            self.assertEqual(res["lesson_id"], lesson["lesson_id"])
            self.assertFalse(res["created"])
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM credit_txn WHERE delta<0").fetchone()[0], 1)

    def test_remedial_only_with_available_content(self):
        db = self.make_db()
        self._seed_all_progress(db, {2: 3})
        client = TestClient(self.make_app(db))
        self.login(client)
        offer = client.get("/api/chapters").json()["chapters"][0]["next"]
        self.assertEqual(offer["kind"], "remedial")
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE item SET status=1 WHERE knowledge_point_id=2 AND purpose=1")
        offer = client.get("/api/chapters").json()["chapters"][0]["next"]
        self.assertEqual(offer["kind"], "unavailable")
        self.assertEqual(client.post("/api/lessons", json={"remedial": True}).status_code, 409)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM lesson_session").fetchone()[0], 0)

    def test_remedial_after_repeated_errors_to_completion(self):
        db = self.make_db(credits=2)
        self._seed_all_progress(db, {2: 0})
        grader = FakeGrader(verdict=0, score=0.0, detail="请检查电阻")
        client = TestClient(self.make_app(db, grader=grader))
        self.login(client)
        original = self.open_lesson(client)
        lesson = original["lesson_id"]
        state = original["snapshot"]
        wrong = {"kind": "numeric", "values": {"R1": "0", "R2": "0"}}
        for _ in range(45):
            prompt = state["prompt"]
            if not prompt:
                action = self.action("start", state["version"])
            elif prompt["kind"] == "summary":
                break
            elif prompt["kind"] == "question":
                if prompt["stage"] == "example":
                    action = self.action("skip", state["version"])
                else:
                    action = self.action("submit", state["version"], input=wrong)
            else:
                action = self.action("continue", state["version"])
            state = self.turn(client, lesson, action)[-1]["snapshot"]
        self.assertEqual(len(grader.calls), 3)
        self.assertEqual(state["prompt"]["kind"], "summary")
        offer = state["prompt"]["next"]
        self.assertEqual(offer["kind"], "remedial")
        self.assertEqual(offer["credit_cost"], 1)
        self.assertEqual(len(offer["targets"]), 1)
        self.assertEqual(client.post("/api/lessons", json={}).status_code, 409)
        self.assertEqual(client.post("/api/lessons", json={"resume_only": True}).status_code, 409)
        self.assertEqual(self.state(client, lesson)["prompt"]["next"], offer)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT SUM(delta) FROM credit_txn").fetchone()[0], 1)
        response = client.post("/api/lessons", json={"chapter_id": CHAPTER_CODE, "remedial": True})
        self.assertEqual(response.status_code, 200, response.text)
        new_id = response.json()["lesson_id"]
        self.assertNotEqual(new_id, lesson)
        self.assertEqual(self.state(client, lesson)["prompt"]["next"]["kind"], "resume")
        current, _ = self.advance_until(client, new_id, lambda p, _: p.get("stage") == "practice")
        self.assertEqual(self.state(client, new_id)["prompt"], current["prompt"])
        self.assertEqual(self.open_lesson(client)["lesson_id"], new_id)
        grader.verdict, grader.score, grader.detail = 1, 1.0, "正确"
        correct = {"kind": "numeric", "values": {
            "R1": "1.5/0.03", "R2": "3/0.045", "explanation": "温度上升，电阻增加，斜率变小"}}
        feedback = self.turn(client, new_id, self.action("submit", current["version"], input=correct))[-1]["snapshot"]
        self.assertEqual(feedback["prompt"]["support"], "repeat")
        end = self.turn(client, new_id, self.action("continue", feedback["version"]))[-1]["snapshot"]
        self.assertEqual(end["prompt"]["next"]["kind"], "chapter_complete")
        self.assertEqual(self.state(client, lesson)["prompt"]["next"]["kind"], "chapter_complete")
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT cycle,verdict FROM answer ORDER BY id").fetchall(),
                             [(0, 0), (1, 0), (2, 0), (3, 1)])
            self.assertEqual(conn.execute("SELECT SUM(delta) FROM credit_txn").fetchone()[0], 0)

    def test_unknown_chapter(self) -> None:
        app = self.make_app(self.make_db())
        client = TestClient(app)
        self.login(client)
        response = client.post("/api/lessons", json={"chapter_id": "nope"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "chapter_not_available")


# ---------------------------------------------------------------------------
# 正常 turn 流程 / 视图模型 / 持久化
# ---------------------------------------------------------------------------

class TurnFlowApiTest(ApiTestBase):
    def test_start_explain_stream_snapshot_and_state_reconstruction(self) -> None:
        db = self.make_db()
        teacher = FakeTeacher()
        teacher.explain_chunks = ["电流通过电阻", "会产生热量。"]
        app = self.make_app(db, teacher=teacher)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]

        before = self.state(client, lesson_id)
        self.assertIsNone(before["prompt"])
        self.assertEqual(before["version"], 1)

        action = self.action("start", 1)
        events = self.turn(client, lesson_id, action)
        self.assertEqual(events[0]["type"], "turn_started")
        self.assertEqual(events[0]["seq"], 1)
        self.assertEqual(events[0]["action_type"], "start")
        self.assertEqual(events[0]["expected_version"], 1)
        types = [event["type"] for event in events]
        self.assertIn("stream_started", types)
        self.assertIn("stream_delta", types)
        self.assertIn("stream_ended", types)
        self.assertIn("prompt", types)
        self.assertEqual(types[-1], "turn_completed")
        self.assertEqual(types.count("stream_started"), 1)
        self.assertEqual(types.count("prompt"), 1)

        stream_started = next(e for e in events if e["type"] == "stream_started")
        header = stream_started["stream"]
        self.assertEqual(header["kind"], "explain")
        self.assertTrue(header["stream_id"])
        self.assertTrue(header["entry_id"])
        self.assertEqual(header["kp_id"], "kp_1")
        self.assertTrue(header["kp_title"])
        self.assertEqual(header["segment"]["index"], 1)
        self.assertGreaterEqual(header["segment"]["total"], 1)
        self.assertIn("title", header["segment"])
        self.assertIn("goal", header["segment"])
        self.assertIsInstance(header["visuals"], list)
        self.assertIsInstance(header["equations"], list)

        deltas = [e for e in events if e["type"] == "stream_delta"]
        self.assertTrue(deltas)
        self.assertTrue(all(e["stream_id"] == header["stream_id"] for e in deltas))
        self.assertEqual("".join(e["text"] for e in deltas), "电流通过电阻会产生热量。")
        stream_ended = next(e for e in events if e["type"] == "stream_ended")
        self.assertEqual(stream_ended["stream_id"], header["stream_id"])

        prompt_event = next(e for e in events if e["type"] == "prompt")
        completed = events[-1]
        snapshot = completed["snapshot"]
        self.assertEqual(prompt_event["prompt"], snapshot["prompt"])
        self.assertNotIn("replayed", completed)
        self.assert_valid_snapshot(snapshot, lesson_id)
        self.assertEqual(snapshot["version"], 2)
        self.assertEqual(snapshot["prompt"]["kind"], "continue")
        self.assertEqual(snapshot["prompt"]["stage"], "explain")
        self.assertEqual(snapshot["prompt"]["kp_id"], "kp_1")
        self.assertEqual(
            [a["id"] for a in snapshot["prompt"]["actions"]],
            ["continue", "rephrase", "skip", "question"],
        )
        self.assertEqual(snapshot["prompt"]["actions"][0]["variant"], "primary")
        self.assertEqual(snapshot["prompt"]["actions"][1]["variant"], "secondary")
        self.assertEqual(snapshot["prompt"]["actions"][1]["label"], "换种讲法")
        self.assertEqual(snapshot["prompt"]["actions"][2]["variant"], "secondary")
        self.assertEqual(snapshot["prompt"]["actions"][2]["label"], "跳过讲解，自己试")
        self.assertEqual(snapshot["prompt"]["actions"][3]["variant"], "ghost")
        self.assertEqual(snapshot["prompt"]["label"], snapshot["prompt"]["actions"][0]["label"])
        self.assertEqual(len(snapshot["timeline"]), 1)
        entry = snapshot["timeline"][0]
        self.assertEqual(entry["kind"], "explain")
        self.assertEqual(entry["id"], header["entry_id"])
        self.assertEqual(entry["kp_id"], "kp_1")
        self.assertEqual(entry["segment_index"], 1)
        self.assertEqual(entry["segment_id"], header["segment"]["id"])
        self.assertEqual(entry["text"], "电流通过电阻会产生热量。")
        self.assertIsInstance(entry["visuals"], list)
        self.assertIsInstance(entry["equations"], list)

        # GET state 从 turn_log 重建一致
        state = self.state(client, lesson_id)
        self.assert_valid_snapshot(state, lesson_id)
        self.assertEqual(state["version"], 2)
        self.assertEqual(state["prompt"], snapshot["prompt"])
        self.assertEqual(state["timeline"], snapshot["timeline"])
        self.assertEqual(state["progress"], snapshot["progress"])
        self.assertIsNone(state["in_progress_turn_id"])

        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        session = conn.execute("SELECT * FROM lesson_session WHERE id=1").fetchone()
        self.assertEqual(session["version"], 2)
        self.assertEqual(session["last_seq"], max(e["seq"] for e in events))
        logs = conn.execute("SELECT * FROM turn_log WHERE lesson_session_id=1 ORDER BY seq").fetchall()
        self.assertEqual([row["kind"] for row in logs], [0, 6])
        self.assertEqual(logs[0]["entry_id"], header["entry_id"])
        self.assertEqual(json.loads(logs[0]["payload"])["text"], entry["text"])
        self.assertIsNotNone(logs[1]["prompt_id"])
        self.assertIsNone(logs[1]["entry_id"])
        idem = conn.execute("SELECT * FROM turn_idempotency").fetchone()
        self.assertEqual(idem["action_id"], action["action_id"])
        self.assertEqual(idem["status"], 1)
        self.assertEqual(idem["final_version"], 2)
        stored_snapshot = json.loads(idem["result_snapshot"])
        self.assertEqual(stored_snapshot["version"], 2)
        # append-only trigger
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE turn_log SET payload='{}' WHERE id=?", (logs[0]["id"],))
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM turn_log WHERE id=?", (logs[0]["id"],))
        conn.close()

    def test_failed_explain_and_followup_replace_same_entry_on_retry(self) -> None:
        teacher = FakeTeacher()
        teacher.explain_chunks = ["半截流"]
        teacher.explain_return_text = ""
        client = TestClient(self.make_app(self.make_db(), teacher=teacher))
        self.login(client)
        lesson = self.open_lesson(client)["lesson_id"]
        events = self.turn(client, lesson, self.action("start", 1))
        snapshot = events[-1]["snapshot"]
        first, = snapshot["timeline"]
        self.assertTrue(first["incomplete"])
        self.assertNotIn("半截流", first["text"])
        self.assertIn("教材原文", first["text"])
        self.assertEqual(next(e for e in events if e["type"] == "stream_ended")["replacement_text"], first["text"])
        self.assertEqual(snapshot["prompt"]["actions"][1]["label"], "重试本段")
        teacher.explain_return_text = "这一段已讲完。"
        snapshot = self.turn(client, lesson, self.action("rephrase", snapshot["version"]))[-1]["snapshot"]
        retried, = snapshot["timeline"]
        self.assertEqual(retried["id"], first["id"])
        self.assertEqual(retried["text"], teacher.explain_return_text)
        self.assertFalse(retried.get("incomplete"))
        self.assertEqual(self.state(client, lesson)["timeline"], snapshot["timeline"])

        teacher.answer_return_text = "你觉得呢？"
        for attempt in range(2):
            action = self.action("question", snapshot["version"], text="为什么？")
            snapshot = self.turn(client, lesson, action)[-1]["snapshot"]
            _, reply = snapshot["timeline"]
            if attempt == 0:
                self.assertTrue(reply["incomplete"])
                reply_id = reply["id"]
                teacher.answer_return_text = "原因在教材中。"
            else:
                self.assertEqual(reply["id"], reply_id)
                self.assertEqual(reply["answer"], teacher.answer_return_text)
                self.assertFalse(reply.get("incomplete"))
        self.assertEqual(self.state(client, lesson)["timeline"], snapshot["timeline"])

    def test_final_message_content_replaces_partial_stream_in_snapshot(self) -> None:
        db = self.make_db()
        teacher = FakeTeacher()
        teacher.explain_chunks = ["半截流式"]
        teacher.explain_return_text = "最终兜底文本"
        app = self.make_app(db, teacher=teacher)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        events = self.turn(client, lesson_id, self.action("start", 1))
        deltas = [e["text"] for e in events if e["type"] == "stream_delta"]
        self.assertEqual(deltas, ["半截流式"])
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["timeline"][0]["text"], "最终兜底文本")
        # 刷新后仍以落库的最终文本为准
        state = self.state(client, lesson_id)
        self.assertEqual(state["timeline"][0]["text"], "最终兜底文本")

    def test_example_skip_practice_hint_followup_submit_retry(self) -> None:
        db = self.make_db()
        grader = FakeGrader(verdict=3, score=0.33, detail="需检查字段：R")
        teacher = FakeTeacher()
        from llm.teacher import FeedbackText
        teacher.feedback_text = FeedbackText(teacher.feedback_text)
        teacher.feedback_text.diagnosis = {
            "status": "candidate", "category": "unknown", "evidence": "5.0",
            "question": "你是怎么算出电阻的？",
        }
        app = self.make_app(db, teacher=teacher, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]

        # start -> continue 直到 example
        state, _ = self.advance_until(
            client, lesson_id, lambda p, s: p.get("stage") == "example" and p["kind"] == "question"
        )
        prompt = state["prompt"]
        self.assertEqual(prompt["stage"], "example")
        self.assertNotIn("progress", prompt)
        self.assertIsNone(prompt["hint"])
        self.assertEqual(prompt["input"]["kind"], "short_text")
        self.assertEqual(
            [a["id"] for a in prompt["actions"]],
            ["submit", "skip", "check_step", "question"],
        )
        self.assertEqual(prompt["actions"][1]["label"], "看解答")
        self.assertEqual(prompt["actions"][2]["label"], "检查一步")
        question_id = prompt["question_id"]

        # skip
        events = self.turn(client, lesson_id, self.action("skip", state["version"]))
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["prompt"]["stage"], "practice")
        practice_prompt = snapshot["prompt"]
        self.assertEqual(practice_prompt["kind"], "question")
        self.assertEqual(practice_prompt["question_id"], "iv_9")
        self.assertEqual(practice_prompt["progress"], {"index": 1, "total": 2})
        self.assertIsNone(practice_prompt["hint"])
        self.assertEqual(practice_prompt["hints"], [])
        self.assertEqual(practice_prompt["attempt"], {"current": 1, "max": 2})
        self.assertEqual(practice_prompt["input"]["kind"], "numeric")
        self.assertEqual(
            [f["key"] for f in practice_prompt["input"]["fields"]], ["R", "P", "W"]
        )
        for field in practice_prompt["input"]["fields"]:
            self.assertNotIn("value", field)
            self.assertNotIn("tolerance", field)
        self.assertEqual(
            [a["id"] for a in practice_prompt["actions"]],
            ["submit", "hint", "check_step", "question"],
        )
        self.assertEqual(practice_prompt["actions"][1]["label"], "给点提示")
        self.assertEqual(practice_prompt["actions"][2]["label"], "检查一步")
        example_entry = snapshot["timeline"][-1]
        self.assertEqual(example_entry["kind"], "example")
        self.assertEqual(example_entry["question_id"], question_id)
        self.assertIsNone(example_entry["submitted"])
        self.assertTrue(example_entry["skipped"])
        self.assertIsNone(example_entry["self_check"])
        self.assertTrue(example_entry["solution"]["text"])
        self.assertIsInstance(example_entry["solution"]["steps"], list)
        self.assertTrue(example_entry["solution"]["steps"])
        self.assertNotIn("progress", prompt)
        version = snapshot["version"]
        practice_qid = practice_prompt["question_id"]
        old_prompt_id = practice_prompt["prompt_id"]
        timeline_len_before_hint = len(snapshot["timeline"])

        # hint
        events = self.turn(client, lesson_id, self.action("hint", version))
        types = [e["type"] for e in events]
        self.assertEqual(types, ["turn_started", "prompt", "turn_completed"])
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        hinted = snapshot["prompt"]
        self.assertEqual(hinted["question_id"], practice_qid)
        self.assertNotEqual(hinted["prompt_id"], old_prompt_id)
        self.assertEqual(hinted["hint"], {"level": 1, "text": "这是第 1 级提示。"})
        self.assertEqual(hinted["hints"], [{"level": 1, "text": "这是第 1 级提示。"}])
        self.assertEqual(hinted["attempt"], {"current": 1, "max": 2})
        self.assertEqual(hinted["actions"][1]["label"], "再给一点提示")
        self.assertEqual(len(snapshot["timeline"]), timeline_len_before_hint)

        # question（追问后回到同题，保留题号/提示）
        events = self.turn(
            client,
            lesson_id,
            self.action("question", version, text=" 为什么用这个公式？ "),
        )
        types = [e["type"] for e in events]
        self.assertIn("stream_started", types)
        header = next(e["stream"] for e in events if e["type"] == "stream_started")
        self.assertEqual(header["kind"], "followup")
        self.assertEqual(header["question"], "为什么用这个公式？")
        self.assertEqual(header["stage"], "practice")
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertEqual(snapshot["prompt"]["question_id"], practice_qid)
        self.assertEqual(snapshot["prompt"]["question_id"], practice_prompt["question_id"])
        self.assertEqual(snapshot["prompt"]["hint"], {"level": 1, "text": "这是第 1 级提示。"})
        followup_entry = snapshot["timeline"][-1]
        self.assertEqual(followup_entry["kind"], "followup")
        self.assertEqual(followup_entry["question"], "为什么用这个公式？")
        self.assertEqual(followup_entry["answer"], "回答第一段。回答第二段。")
        self.assertEqual(followup_entry["stage"], "practice")
        self.assertEqual(followup_entry["id"], header["entry_id"])

        # submit partial
        submitted = {"kind": "numeric", "values": {"R": "5.0", "P": "36", "W": "8640"}}
        events = self.turn(
            client, lesson_id, self.action("submit", version, input=submitted, think_s=12.5)
        )
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        feedback = snapshot["prompt"]
        self.assertEqual(feedback["kind"], "feedback")
        self.assertEqual(feedback["stage"], "practice")
        self.assertEqual(feedback["question_id"], practice_qid)
        self.assertEqual(feedback["verdict"], "partial")
        self.assertEqual(feedback["detail"], "需检查字段：R")
        self.assertEqual(feedback["support"], "hint")
        self.assertEqual(
            feedback["known"],
            ["这次作答已经保存，不会扣掉你之前的正确记录。"],
        )
        self.assertEqual(
            feedback["next_step"],
            "先看上面的反馈，改好后点「再试一次」；也可以点「检查一步」或「问老师」。",
        )
        guidance_text = "".join(feedback["known"]) + feedback["next_step"]
        self.assertNotIn("阈值", guidance_text)
        self.assertNotIn("次数", guidance_text)
        self.assertEqual(feedback["clarification"], "你是怎么算出电阻的？")
        self.assertNotIn("diagnosis", feedback)
        self.assertEqual(feedback["feedback"], "老师反馈：继续加油。")
        self.assertEqual(
            feedback["mastery"],
            {"level": 0.3333, "threshold": 0.75, "evidence_n": 1},
        )
        self.assertEqual(
            [a["id"] for a in feedback["actions"]], ["continue", "retry", "question"]
        )
        practice_entry = snapshot["timeline"][-1]
        self.assertEqual(practice_entry["kind"], "practice")
        self.assertEqual(practice_entry["question_id"], practice_qid)
        self.assertEqual(practice_entry["submitted"], submitted)
        self.assertEqual(practice_entry["verdict"], "partial")
        self.assertEqual(practice_entry["detail"], "需检查字段：R")
        self.assertEqual(practice_entry["feedback"], "老师反馈：继续加油。")
        self.assertEqual(practice_entry["hint_level"], 1)
        self.assertEqual(practice_entry["hints"], [{"level": 1, "text": "这是第 1 级提示。"}])
        self.assertEqual(practice_entry["attempt"], {"current": 1, "max": 2})
        # 判分器收到 JSON 对象字符串
        self.assertEqual(
            json.loads(grader.calls[-1]["submitted"]),
            {"R": "5.0", "P": "36", "W": "8640"},
        )
        self.assertEqual(grader.calls[-1]["item_version_id"], 9)

        calls_before = len(grader.calls)
        teacher.answer_return_text = FeedbackText("检查除法计算。")
        teacher.answer_return_text.diagnosis = {
            "category": "calculation", "status": "revised", "evidence": "12/3算成5",
        }
        events = self.turn(client, lesson_id, self.action("question", version, text="我把12/3算成5"))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertNotIn("clarification", snapshot["prompt"])
        self.assertEqual(snapshot["prompt"]["mastery"], feedback["mastery"])
        self.assertEqual(len(grader.calls), calls_before)
        self.assertNotIn("_diagnosis", json.dumps(events))
        with closing(sqlite3.connect(db)) as conn:
            logs = conn.execute("SELECT payload FROM turn_log ORDER BY seq").fetchall()
        history = [json.loads(row[0])["_diagnosis"] for row in logs if '"_diagnosis"' in row[0]]
        self.assertEqual(history, [teacher.feedback_text.diagnosis, teacher.answer_return_text.diagnosis])
        restored = client.get(f"/api/lessons/{lesson_id}/state").json()
        self.assertNotIn("_diagnosis", json.dumps(restored))
        self.assertEqual(restored["timeline"][-1]["answer"], "检查除法计算。")

        # retry：同 question_id、attempt 2、清空提示
        events = self.turn(client, lesson_id, self.action("retry", version))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        retried = snapshot["prompt"]
        self.assertEqual(retried["kind"], "question")
        self.assertEqual(retried["question_id"], practice_qid)
        self.assertEqual(retried["attempt"], {"current": 2, "max": 2})
        self.assertIsNone(retried["hint"])
        self.assertEqual(retried["hints"], [])
        self.assertEqual(retried["actions"][1]["label"], "给点提示")
        self.assertEqual(len(snapshot["timeline"]), timeline_len_before_hint + 3)

        # attempt 2 再提交：不再提供 retry（MAX_ATTEMPTS=2），且不计 evidence
        events = self.turn(
            client, lesson_id, self.action("submit", version, input=submitted)
        )
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        feedback2 = snapshot["prompt"]
        self.assertEqual(feedback2["support"], "repeat")
        self.assertEqual(feedback2["verdict"], "partial")
        self.assertNotIn("retry", [a["id"] for a in feedback2["actions"]])
        self.assertEqual(feedback2["mastery"]["evidence_n"], 1)
        practice_entry2 = snapshot["timeline"][-1]
        self.assertEqual(practice_entry2["attempt"], {"current": 2, "max": 2})
        self.assertEqual(practice_entry2["hints"], [])
        self.assertEqual(practice_entry2["hint_level"], 0)
        self.assertEqual(practice_entry2["detail"], "需检查字段：R")

    def test_example_submit_self_check(self) -> None:
        db = self.make_db()
        grader = FakeGrader(verdict=1, score=1.0, detail="自检通过")
        app = self.make_app(db, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        state, _ = self.advance_until(
            client, lesson_id, lambda p, s: p.get("stage") == "example" and p["kind"] == "question"
        )
        submitted = {"kind": "short_text", "text": "V=IR"}
        events = self.turn(
            client, lesson_id, self.action("submit", state["version"], input=submitted)
        )
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["prompt"]["stage"], "practice")
        entry = snapshot["timeline"][-1]
        self.assertEqual(entry["kind"], "example")
        self.assertFalse(entry["skipped"])
        self.assertEqual(entry["submitted"], submitted)
        self.assertEqual(entry["self_check"]["verdict"], "correct")
        self.assertEqual(entry["self_check"]["detail"], "自检通过")
        self.assertEqual(entry["self_check"]["score"], 1.0)
        self.assertTrue(entry["solution"]["steps"])

    def test_question_on_continue_and_validation_errors(self) -> None:
        db = self.make_db()
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        events = self.turn(client, lesson_id, self.action("start", 1))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertEqual(snapshot["prompt"]["kind"], "continue")

        question_events = self.turn(
            client, lesson_id, self.action("question", version, text="这段没懂")
        )
        header = next(e["stream"] for e in question_events if e["type"] == "stream_started")
        self.assertEqual(header["kind"], "followup")
        self.assertEqual(header["stage"], "explain")
        snap = question_events[-1]["snapshot"]
        version = snap["version"]
        self.assertEqual(snap["prompt"]["kind"], "continue")
        entry = snap["timeline"][-1]
        self.assertEqual(entry["kind"], "followup")
        self.assertEqual(entry["stage"], "explain")
        self.assertEqual(entry["kp_id"], "kp_1")

        # 空问题 / 非法输入
        response = self.turn(
            client,
            lesson_id,
            self.action("question", version, text="   "),
            expected_status=400,
        )
        self.assertEqual(response.json()["error"]["code"], "invalid_input")
        self.assertEqual(response.json()["error"]["details"]["field"], "text")

        # 动作不合法（continue prompt 不支持 hint/check_step/retry；skip/rephrase 支持）
        for action_type in ("hint", "check_step", "retry"):
            response = self.turn(
                client,
                lesson_id,
                self.action(action_type, version),
                expected_status=400,
            )
            self.assertEqual(response.json()["error"]["code"], "action_not_allowed")
        response = self.turn(
            client,
            lesson_id,
            self.action("start", version),
            expected_status=400,
        )
        self.assertEqual(response.json()["error"]["code"], "action_not_allowed")
        response = self.turn(
            client,
            lesson_id,
            self.action("bogus", version),
            expected_status=400,
        )
        self.assertEqual(response.json()["error"]["code"], "action_not_allowed")
        # version 校验在动作合法性之前：start 携带错误 version 也得 version_conflict
        response = self.turn(
            client,
            lesson_id,
            self.action("start", version - 1),
            expected_status=409,
        )
        self.assertEqual(response.json()["error"]["code"], "version_conflict")
        self.assertIn("snapshot", response.json())

    def test_explain_rephrase_maps_to_followup_and_keeps_state(self) -> None:
        db = self.make_db()
        teacher = FakeTeacher()
        grader = FakeGrader()
        app = self.make_app(db, teacher=teacher, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]

        events = self.turn(client, lesson_id, self.action("start", 1))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertEqual(
            [a["id"] for a in snapshot["prompt"]["actions"]],
            ["continue", "rephrase", "skip", "question"],
        )
        self.assertEqual(
            [t for t in snapshot["timeline"] if t["kind"] == "explain"][0][
                "segment_index"
            ],
            1,
        )

        events = self.turn(client, lesson_id, self.action("rephrase", version))
        header = next(
            e["stream"] for e in events if e["type"] == "stream_started"
        )
        self.assertEqual(header["kind"], "followup")
        self.assertEqual(header["stage"], "explain")
        self.assertIn("换一种讲法", header["question"])
        self.assertIn("完整讲清楚", header["question"])
        self.assertIn("不要反问", header["question"])
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertEqual(snapshot["prompt"]["kind"], "continue")
        self.assertEqual(
            [a["id"] for a in snapshot["prompt"]["actions"]],
            ["continue", "rephrase", "skip", "question"],
        )
        explain_entries = [t for t in snapshot["timeline"] if t["kind"] == "explain"]
        self.assertEqual(len(explain_entries), 1)
        followup = snapshot["timeline"][-1]
        self.assertEqual(followup["kind"], "followup")
        self.assertEqual(followup["stage"], "explain")
        self.assertEqual(followup["question"], header["question"])
        self.assertEqual(snapshot["progress"]["kps"][0]["evidence_n"], 0)
        self.assertEqual(teacher.calls.count("answer_stream"), 1)
        self.assertEqual(grader.calls, [])

        # explain_index 不变：继续后进入下一段讲解
        events = self.turn(client, lesson_id, self.action("continue", version))
        header = next(
            e["stream"] for e in events if e["type"] == "stream_started"
        )
        self.assertEqual(header["kind"], "explain")
        self.assertEqual(header["segment"]["index"], 2)
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["prompt"]["kind"], "continue")
        self.assertEqual(
            len([t for t in snapshot["timeline"] if t["kind"] == "explain"]), 2
        )

    def test_explain_skip_jumps_to_worked_example_and_skips_remaining_segments(self) -> None:
        db = self.make_db()
        teacher = FakeTeacher()
        grader = FakeGrader()
        app = self.make_app(db, teacher=teacher, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]

        events = self.turn(client, lesson_id, self.action("start", 1))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertIn("skip", [a["id"] for a in snapshot["prompt"]["actions"]])
        self.assertEqual(teacher.calls.count("explain_stream"), 1)

        # skip 剩余讲解 → 直接到例题，不再新增讲解流
        events = self.turn(client, lesson_id, self.action("skip", version))
        types = [e["type"] for e in events]
        self.assertNotIn("stream_started", types)
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        prompt = snapshot["prompt"]
        self.assertEqual(prompt["kind"], "question")
        self.assertEqual(prompt["stage"], "example")
        self.assertEqual(
            [a["id"] for a in prompt["actions"]],
            ["submit", "skip", "check_step", "question"],
        )
        self.assertEqual(
            len([t for t in snapshot["timeline"] if t["kind"] == "explain"]), 1
        )
        self.assertEqual(teacher.calls.count("explain_stream"), 1)
        self.assertEqual(grader.calls, [])
        self.assertEqual(snapshot["progress"]["kps"][0]["evidence_n"], 0)

        # 例题 skip → practice，仍未补讲剩余段
        events = self.turn(client, lesson_id, self.action("skip", version))
        snapshot = events[-1]["snapshot"]
        prompt = snapshot["prompt"]
        self.assertEqual(prompt["kind"], "question")
        self.assertEqual(prompt["stage"], "practice")
        self.assertEqual(
            [t["kind"] for t in snapshot["timeline"]],
            ["explain", "example"],
        )
        self.assertTrue(snapshot["timeline"][-1]["skipped"])
        self.assertEqual(teacher.calls.count("explain_stream"), 1)
        self.assertEqual(snapshot["progress"]["kps"][0]["evidence_n"], 0)

        # practice 上 skip / rephrase 不合法
        version = snapshot["version"]
        for action_type in ("skip", "rephrase"):
            response = self.turn(
                client,
                lesson_id,
                self.action(action_type, version),
                expected_status=400,
            )
            self.assertEqual(response.json()["error"]["code"], "action_not_allowed")

    def test_check_step_validation_mapping_and_draft_preservation(self) -> None:
        db = self.make_db()
        teacher = FakeTeacher()
        grader = FakeGrader()
        app = self.make_app(db, teacher=teacher, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]

        state, _ = self.advance_until(
            client,
            lesson_id,
            lambda p, s: p["kind"] == "question" and p.get("stage") == "example",
        )
        version = state["version"]
        example_qid = state["prompt"]["question_id"]
        self.assertIn(
            "check_step", [a["id"] for a in state["prompt"]["actions"]]
        )
        # rephrase 只在 explain ContinuePrompt 合法
        response = self.turn(
            client, lesson_id, self.action("rephrase", version), expected_status=400
        )
        self.assertEqual(response.json()["error"]["code"], "action_not_allowed")

        # draft 校验：非字符串 / 超 1000 字
        for bad_draft in ("字" * 1001, 123):
            response = self.turn(
                client,
                lesson_id,
                self.action("check_step", version, draft=bad_draft),
                expected_status=400,
            )
            self.assertEqual(response.json()["error"]["code"], "invalid_input")
            self.assertEqual(response.json()["error"]["details"]["field"], "draft")

        # 空/缺少 draft → 通用第一步检查文本
        for extra in ({"draft": ""}, {}):
            events = self.turn(
                client, lesson_id, self.action("check_step", version, **extra)
            )
            header = next(
                e["stream"] for e in events if e["type"] == "stream_started"
            )
            self.assertEqual(header["kind"], "followup")
            self.assertEqual(header["stage"], "example")
            self.assertIn("第一步从哪里开始", header["question"])
            self.assertIn("先不要给完整答案", header["question"])
            snapshot = events[-1]["snapshot"]
            version = snapshot["version"]
            self.assertEqual(snapshot["prompt"]["kind"], "question")
            self.assertEqual(snapshot["prompt"]["stage"], "example")
            self.assertEqual(snapshot["prompt"]["question_id"], example_qid)
            self.assertEqual(snapshot["timeline"][-1]["kind"], "followup")
            self.assertEqual(snapshot["timeline"][-1]["stage"], "example")
            self.assertEqual(grader.calls, [])

        # 带草稿 → 草稿文本进入 question，回答后回同一例题
        draft = "我写出 I = U / R"
        events = self.turn(
            client, lesson_id, self.action("check_step", version, draft=draft)
        )
        header = next(
            e["stream"] for e in events if e["type"] == "stream_started"
        )
        self.assertIn(draft, header["question"])
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertEqual(snapshot["prompt"]["question_id"], example_qid)
        self.assertEqual(snapshot["timeline"][-1]["question"], header["question"])

        # 进入 practice 后 check_step 不提交、不消耗机会、不写 answer
        events = self.turn(client, lesson_id, self.action("skip", version))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        practice = snapshot["prompt"]
        self.assertEqual(practice["stage"], "practice")
        self.assertIn("check_step", [a["id"] for a in practice["actions"]])
        practice_qid = practice["question_id"]
        events = self.turn(
            client,
            lesson_id,
            self.action("check_step", version, draft="Resistance=4 Ω"),
        )
        header = next(
            e["stream"] for e in events if e["type"] == "stream_started"
        )
        self.assertEqual(header["kind"], "followup")
        self.assertEqual(header["stage"], "practice")
        self.assertIn("Resistance=4 Ω", header["question"])
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["prompt"]["kind"], "question")
        self.assertEqual(snapshot["prompt"]["question_id"], practice_qid)
        self.assertEqual(snapshot["prompt"]["attempt"], {"current": 1, "max": 2})
        self.assertIsNone(snapshot["prompt"]["hint"])
        self.assertFalse(
            any(t["kind"] == "practice" for t in snapshot["timeline"])
        )
        self.assertEqual(grader.calls, [])

    def test_p6_input_validation(self) -> None:
        db = self.make_db()
        grader = FakeGrader(verdict=0, score=0.0, detail="错误")
        app = self.make_app(db, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        state, _ = self.advance_until(
            client, lesson_id, lambda p, s: p.get("stage") == "example" and p["kind"] == "question"
        )
        version = state["version"]

        # short_text 纯空白 / 非字符串 / 未知 kind
        for bad_input, field in (
            ({"kind": "short_text", "text": "   "}, "text"),
            ({"kind": "short_text", "text": 123}, "text"),
            ({"kind": "numeric", "values": {}}, "kind"),
            ({"kind": "choice", "selected": ["a"]}, "kind"),
        ):
            response = self.turn(
                client,
                lesson_id,
                self.action("submit", version, input=bad_input),
                expected_status=400,
            )
            self.assertEqual(response.json()["error"]["code"], "invalid_input")
            self.assertEqual(response.json()["error"]["details"]["field"], field)
        self.assertEqual(self.state(client, lesson_id)["version"], version)

        # 例题 prompt 上 hint/retry 不合法
        for action_id in ("hint", "retry"):
            response = self.turn(
                client,
                lesson_id,
                self.action(action_id, version),
                expected_status=400,
            )
            self.assertEqual(response.json()["error"]["code"], "action_not_allowed")

        # 合法 short_text 提交进入 practice
        events = self.turn(
            client,
            lesson_id,
            self.action("submit", version, input={"kind": "short_text", "text": "随便写写"}),
        )
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertEqual(snapshot["prompt"]["stage"], "practice")
        for action_id in ("skip", "retry"):
            response = self.turn(
                client,
                lesson_id,
                self.action(action_id, version),
                expected_status=400,
            )
            self.assertEqual(response.json()["error"]["code"], "action_not_allowed")

        # numeric 缺 key / 多 key / 非字符串值 / 类型不匹配
        cases = [
            ({"kind": "numeric", "values": {"P": "36", "W": "8640"}}, "R"),
            ({"kind": "numeric", "values": {"R": "4", "P": "36", "W": "8640", "X": "1"}}, "X"),
            ({"kind": "numeric", "values": {"R": 4, "P": "36", "W": "8640"}}, "R"),
            ({"kind": "short_text", "text": "hello"}, "kind"),
            ({"kind": "unknown", "x": 1}, "kind"),
        ]
        for bad_input, field in cases:
            response = self.turn(
                client,
                lesson_id,
                self.action("submit", version, input=bad_input),
                expected_status=400,
            )
            self.assertEqual(response.json()["error"]["code"], "invalid_input")
            self.assertEqual(response.json()["error"]["details"]["field"], field)
        self.assertEqual(self.state(client, lesson_id)["version"], version)

        # Input errors keep the same version and do not spend the first attempt.
        before = len(grader.calls)
        for value in (" ", "abc", "4/0", "4 A", "4=5"):
            response = self.turn(client, lesson_id, self.action("submit", version, input={
                "kind": "numeric", "values": {"R": value, "P": "36", "W": "8640"},
            }), expected_status=400)
            self.assertEqual(response.json()["error"]["details"]["field"], "R")
        self.assertEqual(self.state(client, lesson_id)["version"], version)
        self.assertEqual(len(grader.calls), before)
        values = {"R": "12/3", "P": "3*12", "W": "8.64 kJ"}
        submitted = {"kind": "numeric", "values": values}
        events = self.turn(client, lesson_id, self.action("submit", version, input=submitted))
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["prompt"]["kind"], "feedback")
        self.assertEqual(json.loads(grader.calls[-1]["submitted"]), values)
        self.assertEqual(snapshot["timeline"][-1]["submitted"], submitted)
        self.assertEqual(snapshot["timeline"][-1]["attempt"]["current"], 1)

    def test_data_only_economics_multipart_flow(self):
        from llm.grader import LLMGrader
        from unittest.mock import Mock

        db = self.make_db()
        spec = {"type": "multi_part", "parts": [
            {"id": "revenue", "label": "营业收入", "marks": 4, "input": {
                "kind": "numeric", "fields": [{"key": "total", "label": "收入", "value": 12, "unit": "EUR"}]}},
            {"id": "change", "label": "收入变化", "marks": 2, "input": {
                "kind": "choice", "correct": ["up"], "options": [
                    {"id": "up", "label": "上升"}, {"id": "down", "label": "下降"}]}},
            {"id": "why", "label": "解释", "marks": 4, "input": {
                "kind": "short_text", "rubric": "单价不变时，收入与销量成正比"}},
        ]}
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("""UPDATE item_version SET answer_type=4, stem=?,answer_spec=?
                            WHERE id=9""", ("单价 2 欧元，卖 6 件。求收入。销量翻倍时收入如何变化？解释。",
                                           json.dumps(spec)))
        gateway = Mock()
        gateway.complete_json.return_value = ({"why": {"verdict": "correct", "detail": "说明了正比关系"}}, None)
        client = TestClient(self.make_app(db, grader=LLMGrader(gateway)))
        self.login(client)
        lesson = self.open_lesson(client)["lesson_id"]
        state, _ = self.advance_until(client, lesson, lambda p, _: p.get("stage") == "practice")
        public = state["prompt"]["input"]
        self.assertEqual(public["kind"], "multi_part")
        for key in ("rubric", "correct", "value"):
            self.assertNotIn(f'"{key}"', json.dumps(public))
        def submit(parts):
            return self.action("submit", state["version"], input={"kind": "multi_part", "parts": parts})
        for bad in ({}, {"change": {"kind": "choice", "selected": ["unknown"]}},
                    {"revenue": {"kind": "numeric", "values": {"total": "2+"}}}):
            self.turn(client, lesson, submit(bad), expected_status=400)
        parts = {"revenue": {"kind": "numeric", "values": {"total": "2*3*2"}},
                 "change": {"kind": "choice", "selected": ["up"]}}
        state = self.turn(client, lesson, submit(parts))[-1]["snapshot"]
        self.assertEqual(state["prompt"]["verdict"], "partial")
        self.assertIn("未作答", state["prompt"]["detail"])
        state = self.turn(client, lesson, self.action("retry", state["version"]))[-1]["snapshot"]
        parts["why"] = {"kind": "short_text", "text": "单价不变，卖两倍收入就翻倍"}
        state = self.turn(client, lesson, submit(parts))[-1]["snapshot"]
        self.assertEqual(state["prompt"]["verdict"], "correct")
        self.assertEqual(self.state(client, lesson)["timeline"][-1]["submitted"]["parts"], parts)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT score FROM answer ORDER BY id").fetchall(), [(0.6,), (1.0,)])
        gateway.complete_json.assert_called_once()

    def test_mixed_water_calculation_only_then_one_reason(self):
        from unittest.mock import Mock
        from llm.grader import LLMGrader

        db = self.make_db()
        # Use the real Q21 in the first practice slot in this temporary lesson.
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE item SET status=1 WHERE knowledge_point_id=1 AND purpose=1")
            # Q21 is in the teacher exception queue by default; approve it in this
            # private temporary DB to exercise mixed grading.
            conn.execute("UPDATE item SET knowledge_point_id=1 WHERE code LIKE '%:q:water:21'")
            conn.execute(
                "UPDATE item_version SET status=4, is_current=1 WHERE item_id="
                "(SELECT id FROM item WHERE code LIKE '%:q:water:21')"
            )
        gateway = Mock()
        gateway.complete_json.return_value = ({"reason1": {
            "verdict": "correct", "detail": "向环境散热成立",
        }}, None)
        client = TestClient(self.make_app(db, grader=LLMGrader(gateway)))
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        state, _ = self.advance_until(client, lesson_id, lambda p, _: p.get("stage") == "practice")
        spec = state["prompt"]["input"]
        self.assertEqual([p["key"] for p in spec["written"]], ["reason1", "reason2"])
        self.assertNotIn("rubric", json.dumps(state))
        values = dict(W="4.3*3600000", delta_T="65-10", m="15480000/4180/55")
        for invalid in (1, "x" * 1001):
            response = self.turn(client, lesson_id, self.action("submit", state["version"],
                input={"kind": "numeric", "values": dict(values, reason1=invalid)}), expected_status=400)
            self.assertEqual(response.json()["error"]["details"]["field"], "reason1")
        for attempt in (1, 2):
            if attempt == 2:
                state = self.turn(client, lesson_id, self.action("retry", state["version"]))[-1]["snapshot"]
                values["reason1"] = "向环境散热"
            state = self.turn(client, lesson_id, self.action("submit", state["version"],
                input={"kind": "numeric", "values": values}))[-1]["snapshot"]
            self.assertEqual(state["prompt"]["verdict"], "partial")
            self.assertIn("未作答", state["prompt"]["detail"])
            self.assertNotIn("全部正确", state["prompt"]["detail"])
            restored = self.state(client, lesson_id)
            self.assertEqual(restored["timeline"][-1]["submitted"]["values"], values)
            self.assertEqual(restored["timeline"][-1]["detail"], state["prompt"]["detail"])
            self.assertNotIn("rubric", json.dumps(restored))
        gateway.complete_json.assert_called_once()
        with closing(sqlite3.connect(db)) as conn:
            scores = conn.execute("SELECT score FROM answer WHERE source=0 ORDER BY id").fetchall()
        self.assertEqual(scores, [(1/3,), (2/3,)])

    def test_needs_judge_keeps_retry_and_mastery_not_incremented(self) -> None:
        db = self.make_db()
        grader = FakeGrader(verdict=2, score=None, detail="判分器暂时无法判定")
        app = self.make_app(db, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        state, _ = self.advance_until(
            client, lesson_id, lambda p, s: p.get("stage") == "practice" and p["kind"] == "question"
        )
        version = state["version"]
        events = self.turn(
            client,
            lesson_id,
            self.action(
                "submit",
                version,
                input={"kind": "numeric", "values": {"R": "4", "P": "36", "W": "8640"}},
            ),
        )
        snapshot = events[-1]["snapshot"]
        prompt = snapshot["prompt"]
        self.assertEqual(prompt["verdict"], "needs_judge")
        self.assertIn("retry", [a["id"] for a in prompt["actions"]])
        self.assertEqual(
            prompt["known"], ["这次作答已经保存，不计分也不算答错。"]
        )
        self.assertIn("重判原答", prompt["next_step"])
        self.assertEqual(prompt["mastery"]["evidence_n"], 0)
        self.assertEqual(snapshot["timeline"][-1]["verdict"], "needs_judge")


class RecoverPracticeTest(ApiTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.db = self.make_db()
        self.grader = FakeGrader()
        self.app = self.make_app(self.db, grader=self.grader)
        self.client = TestClient(self.app)
        self.login(self.client)
        self.lesson = self.open_lesson(self.client)["lesson_id"]
        self.url = f"/api/lessons/{self.lesson}/regrade"
        state, _ = self.advance_until(
            self.client, self.lesson,
            lambda p, s: p.get("stage") == "practice" and p["kind"] == "question",
        )
        self.snapshot = state
        self.step("submit", input={"kind": "numeric", "values": {"R": "4", "P": "36", "W": "8640"}})
        self.step("continue")
        self.original = {"kind": "short_text", "text": "my original answer"}
        self.grader.verdict = 2
        self.grader.score = None
        self.grader.detail = "无法判定"
        self.step("submit", input=self.original)
        self.sid = self.snapshot["regrades"][0]["submission_id"]
        self.assertEqual(self.snapshot["regrades"][0]["status"], "pending")
        self.payload = {"submission_id": self.sid}
        self.grader.verdict, self.grader.score, self.grader.detail = 1, 1.0, "正确"

    def step(self, action: str, **kwargs):
        events = self.turn(self.client, self.lesson, self.action(action, self.snapshot["version"], **kwargs))
        self.snapshot = events[-1]["snapshot"]

    def recover(self):
        response = self.client.post(self.url, json=self.payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.snapshot = response.json()
        return self.snapshot

    def test_refresh_regrade_replay_and_continue_use_new_result(self):
        n = len(self.grader.calls)
        self.assertEqual(self.state(self.client, self.lesson)["regrades"], self.snapshot["regrades"])
        self.assertEqual(len(self.grader.calls), n)
        before = self.snapshot
        after = self.recover()
        self.assertEqual(after["regrades"][0]["status"], "graded")
        self.assertEqual(after["prompt"]["verdict"], "correct")
        self.assertEqual(after["prompt"]["mastery"]["evidence_n"], 2)
        self.assertEqual(after["timeline"][-1]["id"], before["timeline"][-1]["id"])
        self.assertEqual(after["timeline"][-1]["submitted"], self.original)
        self.assertEqual(after["timeline"][-1]["verdict"], "correct")
        self.assertEqual(self.recover()["version"], after["version"])
        self.assertEqual(self.state(self.client, self.lesson)["timeline"], after["timeline"])
        self.assertEqual(len(self.grader.calls), n + 1)
        self.assertEqual(self.grader.calls[-1]["submitted"], self.original["text"])
        self.step("continue")
        self.assertEqual(self.snapshot["progress"]["kps"][0]["status"], "passed")
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM answer WHERE source=0").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM credit_txn WHERE delta<0").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM event WHERE name=7").fetchone()[0], 2)

    def test_ended_lesson_keeps_frozen_summary_and_original_answer(self):
        self.step("continue")
        ended = self.snapshot
        self.assertEqual(ended["status"], "ended")
        after = self.recover()
        self.assertEqual(after["status"], "ended")
        self.assertEqual(after["prompt"], ended["prompt"])
        self.assertEqual(after["progress"], ended["progress"])
        self.assertEqual(after["regrades"][0]["verdict"], "correct")
        self.assertEqual(self.state(self.client, self.lesson)["progress"], ended["progress"])

    def test_duplicate_while_grading_and_failure_are_bounded(self):
        started, release = Event(), Event()
        calls = []

        def timeout(item, submitted, **kwargs):
            calls.append(submitted)
            started.set()
            release.wait(5)
            raise TimeoutError

        self.app.state.service.grader = timeout
        with ThreadPoolExecutor(max_workers=1) as pool:
            request = pool.submit(self.client.post, self.url, json=self.payload)
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(self.client.post(self.url, json=self.payload).status_code, 409)
            finally:
                release.set()
            self.assertEqual(request.result().json()["regrades"][0]["status"], "review")
        after = self.recover()
        self.assertEqual(calls, [self.original["text"]])
        self.assertEqual(after["regrades"][0]["status"], "review")
        self.assertIn("待复核", after["prompt"]["feedback"])
        self.assertEqual(after["prompt"]["mastery"]["evidence_n"], 1)
        self.assertEqual(after["timeline"][-1]["submitted"], self.original)
        self.assertEqual(self.state(self.client, self.lesson)["regrades"], after["regrades"])

    def test_regrade_requires_owned_pending_submission(self):
        n = len(self.grader.calls)
        self.assertEqual(TestClient(self.app).post(self.url, json=self.payload).status_code, 401)
        self.assertEqual(self.client.post(self.url, json={"submission_id": "other"}).status_code, 400)
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE answer SET student_id=1 WHERE submission_id=?", (self.sid,))
            conn.commit()
        self.assertEqual(self.client.post(self.url, json=self.payload).status_code, 400)
        self.assertEqual(len(self.grader.calls), n)


# ---------------------------------------------------------------------------
# 复习流程
# ---------------------------------------------------------------------------

class ReviewApiTest(ApiTestBase):
    def make_review_db(self) -> Path:
        db = self.make_db()
        conn = sqlite3.connect(db)
        now = self.clock[0]
        conn.execute(
            "INSERT INTO student_memory(tenant_id,student_id,chapter_id,kp_id,kind,memory_key,"
            "content,structured,confidence,evidence_count,source,status,last_seen_at,created_at,updated_at) "
            "VALUES (1,2,1,NULL,3,'lesson_summary:99','prev',?,1.0,1,0,1,?,?,?)",
            (
                json.dumps(
                    {"weak_kp_ids": [1, 4], "covered_kp_ids": [1, 4], "next_review_kp_ids": [1, 4]}
                ),
                now - 1000,
                now - 1000,
                now - 1000,
            ),
        )
        # Q12 is in the default teacher exception queue; approve it in this private
        # temporary DB so the review flow still exercises two home-circuit questions.
        conn.execute(
            "UPDATE item_version SET status=4, is_current=1 WHERE item_id="
            "(SELECT id FROM item WHERE code LIKE '%:q:home:12')"
        )
        conn.commit()
        conn.close()
        return db

    def test_review_question_feedback_followup_continue_flow(self) -> None:
        db = self.make_review_db()
        grader = FakeGrader(verdict=0, score=0.0, detail="缺少关键点")
        app = self.make_app(db, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]

        events = self.turn(client, lesson_id, self.action("start", 1))
        types = [e["type"] for e in events]
        self.assertEqual(types, ["turn_started", "prompt", "turn_completed"])
        snapshot = events[-1]["snapshot"]
        self.assert_valid_snapshot(snapshot, lesson_id)
        self.assertEqual(snapshot["version"], 2)
        self.assertEqual(len(snapshot["timeline"]), 0)
        review_prompt = snapshot["prompt"]
        self.assertEqual(review_prompt["kind"], "question")
        self.assertEqual(review_prompt["stage"], "review")
        self.assertEqual(review_prompt["progress"], {"index": 1, "total": 2})
        self.assertIsNone(review_prompt["hint"])
        self.assertEqual(
            [a["id"] for a in review_prompt["actions"]], ["submit", "question"]
        )
        self.assertEqual(review_prompt["deadline"]["kind"], "review")
        review_deadline = review_prompt["deadline"]["at_ms"]
        self.assertEqual(
            {d["kind"]: d["at_ms"] for d in snapshot["deadlines"]},
            {"lesson": snapshot["lesson"]["ends_at_ms"], "review": review_deadline},
        )
        self.assertEqual(review_deadline, self.clock[0] + 5 * 60 * 1000)

        # 复习题不提供 check_step / rephrase / skip 辅助
        version = snapshot["version"]
        for action_type in ("check_step", "rephrase", "skip"):
            response = self.turn(
                client,
                lesson_id,
                self.action(action_type, version),
                expected_status=400,
            )
            self.assertEqual(
                response.json()["error"]["code"], "action_not_allowed"
            )

        # 截止前 continue：安全重停同一题（不推进、无 timeline）
        qid = review_prompt["question_id"]
        events = self.turn(client, lesson_id, self.action("continue", version))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertEqual(snapshot["prompt"]["stage"], "review")
        self.assertEqual(snapshot["prompt"]["question_id"], qid)
        self.assertEqual(snapshot["prompt"]["progress"], {"index": 1, "total": 2})
        self.assertNotEqual(snapshot["prompt"]["prompt_id"], review_prompt["prompt_id"])
        self.assertEqual(snapshot["timeline"], [])

        # 提交复习题：停在 review_feedback 门
        submitted = {"kind": "numeric", "values": {"I_each": "0.2", "I_total": "1", "I_after": "1"}}
        events = self.turn(
            client,
            lesson_id,
            self.action("submit", version, input=submitted),
        )
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        feedback = snapshot["prompt"]
        self.assertEqual(feedback["kind"], "feedback")
        self.assertEqual(feedback["stage"], "review")
        self.assertEqual(feedback["question_id"], qid)
        self.assertEqual(feedback["verdict"], "incorrect")
        self.assertEqual(feedback["detail"], "缺少关键点")
        self.assertIn("feedback", feedback)
        self.assertNotIn("mastery", feedback)
        self.assertNotIn("hint", feedback)
        self.assertEqual(feedback["progress"], {"index": 1, "total": 2})
        self.assertEqual(
            feedback["known"], ["这道复习题不计入本章的掌握记录。"]
        )
        self.assertEqual(feedback["next_step"], "点「继续下一题」。")
        self.assertEqual(
            [(a["id"], a["variant"], a["label"]) for a in feedback["actions"]],
            [("continue", "primary", "继续下一题"), ("question", "ghost", "问老师")],
        )
        self.assertEqual(
            {d["kind"]: d["at_ms"] for d in snapshot["deadlines"]},
            {"lesson": snapshot["lesson"]["ends_at_ms"], "review": review_deadline},
        )
        entry = snapshot["timeline"][-1]
        self.assertEqual(entry["kind"], "review")
        self.assertEqual(entry["question_id"], qid)
        self.assertEqual(entry["submitted"], submitted)
        self.assertEqual(entry["verdict"], "incorrect")
        self.assertEqual(entry["detail"], "缺少关键点")
        self.assertEqual(entry["attempt"], {"current": 1, "max": 1})
        # 复习不计 mastery
        kp_after = self.state(client, lesson_id)["progress"]["kps"][0]
        self.assertEqual(kp_after["evidence_n"], 0)

        # 反馈门追问：followup stage=feedback，返回同一反馈门
        events = self.turn(
            client, lesson_id, self.action("question", version, text="为什么？")
        )
        header = next(e["stream"] for e in events if e["type"] == "stream_started")
        self.assertEqual(header["kind"], "followup")
        self.assertEqual(header["stage"], "feedback")
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertEqual(snapshot["prompt"]["kind"], "feedback")
        self.assertEqual(snapshot["prompt"]["stage"], "review")
        self.assertEqual(snapshot["prompt"]["question_id"], qid)
        self.assertEqual(snapshot["prompt"]["verdict"], "incorrect")
        self.assertEqual(snapshot["prompt"]["progress"], {"index": 1, "total": 2})
        self.assertEqual(snapshot["prompt"]["actions"], feedback["actions"])
        self.assertNotEqual(snapshot["prompt"]["prompt_id"], feedback["prompt_id"])
        follow = snapshot["timeline"][-1]
        self.assertEqual(follow["kind"], "followup")
        self.assertEqual(follow["stage"], "feedback")

        # continue → 下一道复习题
        events = self.turn(client, lesson_id, self.action("continue", version))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        next_prompt = snapshot["prompt"]
        self.assertEqual(next_prompt["kind"], "question")
        self.assertEqual(next_prompt["stage"], "review")
        self.assertEqual(next_prompt["progress"], {"index": 2, "total": 2})
        self.assertNotEqual(next_prompt["question_id"], qid)
        self.assertEqual(len(snapshot["timeline"]), 2)  # 无新增
        self.assertEqual(next_prompt["input"]["kind"], "short_text")

        # 提交最后一道复习题 -> 反馈门 continue 标签为「继续」
        events = self.turn(
            client,
            lesson_id,
            self.action(
                "submit",
                version,
                input={"kind": "short_text", "text": "A meter measures energy."},
            ),
        )
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        feedback2 = snapshot["prompt"]
        self.assertEqual(feedback2["stage"], "review")
        self.assertEqual(feedback2["progress"], {"index": 2, "total": 2})
        self.assertEqual(
            feedback2["known"], ["这道复习题不计入本章的掌握记录。"]
        )
        self.assertEqual(feedback2["next_step"], "点「继续」回到讲解/学习。")
        self.assertEqual(feedback2["actions"][0]["label"], "继续")
        self.assertNotIn("retry", [a["id"] for a in feedback2["actions"]])
        self.assertEqual(snapshot["timeline"][-1]["attempt"], {"current": 1, "max": 1})

        # continue → review_end → 同 turn explain 流
        events = self.turn(client, lesson_id, self.action("continue", version))
        types = [e["type"] for e in events]
        self.assertIn("stream_started", types)
        header = next(e["stream"] for e in events if e["type"] == "stream_started")
        self.assertEqual(header["kind"], "explain")
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["version"], version + 1)
        self.assertEqual(snapshot["prompt"]["kind"], "continue")
        self.assertEqual(snapshot["prompt"]["stage"], "explain")
        self.assertEqual(
            [e["kind"] for e in snapshot["timeline"]],
            ["review", "followup", "review", "explain"],
        )
        self.assertFalse(any(d["kind"] == "review" for d in snapshot["deadlines"]))

    def test_review_deadline_continue_skips_remaining_and_explains(self) -> None:
        db = self.make_review_db()
        app = self.make_app(db, grader=FakeGrader(verdict=0, score=0.0, detail="错"))
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        events = self.turn(client, lesson_id, self.action("start", 1))
        snapshot = events[-1]["snapshot"]
        review_deadline = snapshot["prompt"]["deadline"]["at_ms"]
        version = snapshot["version"]
        # 超过 review deadline，但 lesson 未到点
        self.clock[0] = review_deadline + 1
        events = self.turn(client, lesson_id, self.action("continue", version))
        types = [e["type"] for e in events]
        self.assertIn("stream_started", types)
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["version"], version + 1)
        self.assertEqual(snapshot["prompt"]["kind"], "continue")
        self.assertEqual(snapshot["status"], "active")
        self.assertFalse(any(d["kind"] == "review" for d in snapshot["deadlines"]))
        # 无反馈门、没有 review 条目
        self.assertEqual(snapshot["timeline"][-1]["kind"], "explain")

    def test_review_feedback_gate_after_deadline_question_and_continue(self) -> None:
        db = self.make_review_db()
        app = self.make_app(db, grader=FakeGrader(verdict=0, score=0.0, detail="错"))
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        events = self.turn(client, lesson_id, self.action("start", 1))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        events = self.turn(
            client,
            lesson_id,
            self.action("submit", version, input={
                "kind": "numeric", "values": {"I_each": "0.2", "I_total": "1", "I_after": "1"}
            }),
        )
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        feedback = snapshot["prompt"]
        self.assertEqual(feedback["stage"], "review")
        review_deadline = [d for d in snapshot["deadlines"] if d["kind"] == "review"][0]["at_ms"]

        # 反馈门到点后 question 仍只受 lesson 时间盒约束，回答后回同一反馈门
        self.clock[0] = review_deadline + 10_000
        events = self.turn(
            client, lesson_id, self.action("question", version, text="再解释一下")
        )
        started = [e["stream"] for e in events if e["type"] == "stream_started"]
        self.assertEqual([s["kind"] for s in started], ["followup"])
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        self.assertEqual(snapshot["prompt"]["kind"], "feedback")
        self.assertEqual(snapshot["prompt"]["stage"], "review")
        self.assertEqual(snapshot["prompt"]["question_id"], feedback["question_id"])
        self.assertNotEqual(snapshot["prompt"]["prompt_id"], feedback["prompt_id"])
        self.assertEqual(snapshot["prompt"]["actions"], feedback["actions"])
        self.assertEqual(snapshot["deadlines"][1]["kind"], "review")

        # continue（还有剩余题但 review deadline 已过）→ review_timeout → explain 流
        events = self.turn(client, lesson_id, self.action("continue", version))
        started = [e["stream"] for e in events if e["type"] == "stream_started"]
        self.assertEqual([s["kind"] for s in started], ["explain"])
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["prompt"]["kind"], "continue")
        self.assertEqual(snapshot["prompt"]["stage"], "explain")
        self.assertFalse(any(d["kind"] == "review" for d in snapshot["deadlines"]))
        self.assertEqual(
            [entry["kind"] for entry in snapshot["timeline"]],
            ["review", "followup", "explain"],
        )

    def test_review_followup_timeout_two_streams(self) -> None:
        db = self.make_review_db()
        teacher = FakeTeacher()
        teacher.on_answer_stream = lambda: self.clock.__setitem__(
            0, self.clock[0] + 6 * 60 * 1000
        )
        app = self.make_app(db, teacher=teacher, grader=FakeGrader())
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        events = self.turn(client, lesson_id, self.action("start", 1))
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        events = self.turn(
            client, lesson_id, self.action("question", version, text="为什么？")
        )
        started = [e["stream"] for e in events if e["type"] == "stream_started"]
        self.assertEqual([s["kind"] for s in started], ["followup", "explain"])
        self.assertNotEqual(started[0]["stream_id"], started[1]["stream_id"])
        self.assertNotEqual(started[0]["entry_id"], started[1]["entry_id"])
        ended = [e for e in events if e["type"] == "stream_ended"]
        self.assertEqual(
            [e["stream_id"] for e in ended],
            [s["stream_id"] for s in started],
        )
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["prompt"]["kind"], "continue")
        self.assertEqual(
            [entry["kind"] for entry in snapshot["timeline"]],
            ["followup", "explain"],
        )
        self.assertFalse(any(d["kind"] == "review" for d in snapshot["deadlines"]))


# ---------------------------------------------------------------------------
# 过期 / 总结
# ---------------------------------------------------------------------------

class TimeboxSummaryApiTest(ApiTestBase):
    def test_overdue_lesson_settles_summary_timeout(self) -> None:
        db = self.make_db(credits=2)
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]
        ends_at = opened["snapshot"]["lesson"]["ends_at_ms"]

        state, _ = self.advance_until(
            client, lesson_id, lambda p, s: p.get("stage") == "practice" and p["kind"] == "question"
        )
        version = state["version"]
        self.clock[0] = ends_at + 120_000
        overdue_state = self.state(client, lesson_id)
        self.assertEqual(overdue_state["status"], "active")
        self.assertLess(overdue_state["deadlines"][0]["at_ms"], overdue_state["server_time_ms"])

        # 过期后在 practice 题上发 continue（不在 actions 中）也要触发时间盒守卫
        events = self.turn(client, lesson_id, self.action("continue", version))
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["status"], "ended")
        self.assertEqual(snapshot["lesson"]["ended_reason"], "timeout")
        prompt = snapshot["prompt"]
        self.assertEqual(prompt["kind"], "summary")
        self.assertEqual(prompt["lesson_status"], "ended")
        self.assertEqual(prompt["actions"], [])
        self.assertEqual(prompt["lesson_evidence"], {})
        self.assertEqual(prompt["unverified_kp_ids"], prompt["covered_kp_ids"])
        self.assertTrue(prompt["unverified_kp_ids"])
        self.assertFalse(prompt["chapter_complete"])
        self.assertEqual(prompt["next"]["kind"], "next_lesson")
        self.assertEqual(snapshot["timeline"][-1]["kind"], "summary")
        # prompt 事件与终帧一致
        prompt_event = next(e for e in events if e["type"] == "prompt")
        self.assertEqual(prompt_event["prompt"], prompt)

        state = self.state(client, lesson_id)
        self.assertEqual(state["status"], "ended")
        self.assertEqual(state["prompt"]["kind"], "summary")

        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        session = conn.execute("SELECT * FROM lesson_session WHERE id=1").fetchone()
        self.assertEqual(session["status"], 3)
        self.assertEqual(session["ended_reason"], 1)
        names = [row["name"] for row in conn.execute("SELECT name FROM event WHERE lesson_session_id=1")]
        self.assertIn(6, names)  # lesson_timeout
        memory = conn.execute(
            "SELECT * FROM student_memory WHERE student_id=2 AND kind=3 AND memory_key='lesson_summary:1'"
        ).fetchone()
        self.assertIsNotNone(memory)
        conn.close()

        self.assertTrue(prompt["covered_kp_ids"])
        self.assertEqual(prompt["unverified_kp_ids"], prompt["covered_kp_ids"])
        self.assertEqual(prompt["weak_kp_ids"], [])
        self.assertEqual(snapshot["timeline"][-1]["chapter_progress"], prompt["chapter_progress"])

        # 结算后再次开课创建新节
        reopened = self.open_lesson(client)
        self.assertTrue(reopened["created"])
        self.assertNotEqual(reopened["lesson_id"], lesson_id)
        self.assertEqual(reopened["snapshot"]["version"], 1)

        with sqlite3.connect(db) as conn:
            conn.execute("UPDATE kp_progress SET status=2, level=1.0, evidence_n=1 WHERE student_id=2")
        history = self.state(client, lesson_id)
        self.assertEqual(history["progress"], snapshot["progress"])
        self.assertEqual(history["prompt"]["chapter_progress"], prompt["chapter_progress"])
        self.assertEqual(history["timeline"][-1], snapshot["timeline"][-1])

    def test_overdue_start_settles_timeout(self) -> None:
        db = self.make_db()
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]
        ends_at = opened["snapshot"]["lesson"]["ends_at_ms"]
        self.clock[0] = ends_at + 61_000
        events = self.turn(client, lesson_id, self.action("start", 1))
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["status"], "ended")
        self.assertEqual(snapshot["lesson"]["ended_reason"], "timeout")
        self.assertEqual(snapshot["prompt"]["kind"], "summary")
        self.assertEqual(snapshot["timeline"][-1]["kind"], "summary")

    def test_chapter_complete_summary_prompt(self) -> None:
        db = self.make_db()
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        conn = sqlite3.connect(db)
        conn.execute(
            "UPDATE kp_progress SET status=2, level=1.0, evidence_n=1 WHERE student_id=2"
        )
        conn.commit()
        conn.close()
        events = self.turn(client, lesson_id, self.action("start", 1))
        types = [e["type"] for e in events]
        self.assertEqual(types, ["turn_started", "prompt", "turn_completed"])
        snapshot = events[-1]["snapshot"]
        prompt = snapshot["prompt"]
        self.assertEqual(snapshot["status"], "ended")
        self.assertEqual(snapshot["lesson"]["ended_reason"], "completed")
        self.assertTrue(prompt["chapter_complete"])
        self.assertEqual(prompt["lesson_status"], "ended")
        self.assertEqual(prompt["covered_kp_ids"], [])
        self.assertEqual(prompt["mastered_kp_ids"], [])
        self.assertEqual(prompt["unverified_kp_ids"], [])
        self.assertEqual(prompt["explained_kp_ids"], [])
        self.assertEqual(prompt["chapter_progress"], {"mastered": 5, "total": 5})
        self.assertEqual(prompt["weak_kp_ids"], [])
        self.assertEqual(
            prompt["next"], {"kind": "chapter_complete", "label": "本章已完成"}
        )
        self.assertEqual(prompt["actions"], [])
        self.assertTrue(snapshot["progress"]["chapter_complete"])
        self.assertIsNone(snapshot["progress"]["current_kp_id"])
        self.assertEqual(snapshot["timeline"][-1]["kind"], "summary")
        response = client.post("/api/lessons", json={})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "chapter_complete")

    def test_settled_crash_window_recovery(self) -> None:
        db = self.make_db()
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]
        now = self.clock[0]
        conn = sqlite3.connect(db)
        conn.execute(
            "UPDATE lesson_session SET status=3, ended_reason=1 WHERE id=1"
        )
        conn.execute(
            "INSERT INTO student_memory(tenant_id,student_id,chapter_id,kp_id,kind,memory_key,"
            "content,structured,confidence,evidence_count,source,status,last_seen_at,created_at,updated_at) "
            "VALUES (1,2,1,NULL,3,'lesson_summary:1',?,?,1.0,1,0,1,?,?,?)",
            (
                "本节覆盖 1 个 KP；需要复习的 KP：1。",
                json.dumps({"weak_kp_ids": [1], "covered_kp_ids": [1]}),
                now,
                now,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO turn_idempotency(tenant_id,lesson_session_id,action_id,turn_id,"
            "action_payload,status,created_at,updated_at) VALUES (1,1,'crash1','t_crash',?,0,?,?)",
            (
                json.dumps({"type": "start", "action_id": "crash1", "expected_version": 1}),
                now,
                now,
            ),
        )
        conn.commit()
        conn.close()

        state = self.state(client, lesson_id)
        self.assertEqual(state["status"], "ended")
        self.assertEqual(state["prompt"]["kind"], "summary")
        self.assertIsNone(state["in_progress_turn_id"])
        self.assertTrue(state["prompt"]["text"].startswith("本节覆盖 1 个 KP"))
        self.assertNotIn("chapter_progress", state["prompt"])
        self.assertNotIn("mastered_kp_ids", state["prompt"])

        events = self.turn(
            client,
            lesson_id,
            {"type": "start", "action_id": "crash1", "expected_version": 1},
        )
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "turn_completed")
        self.assertTrue(events[0]["replayed"])
        snapshot = events[0]["snapshot"]
        self.assertEqual(snapshot["status"], "ended")
        self.assertEqual(snapshot["prompt"]["kind"], "summary")
        self.assertEqual(snapshot["version"], 2)
        self.assertEqual(snapshot["timeline"][-1]["kind"], "summary")
        # 再读 state 不应重复产生 summary 条目
        state = self.state(client, lesson_id)
        self.assertEqual(state["version"], 2)
        self.assertEqual(len(state["timeline"]), 1)
        conn = sqlite3.connect(db)
        idem = conn.execute("SELECT status, final_version FROM turn_idempotency").fetchone()
        self.assertEqual(idem, (1, 2))
        conn.close()


# ---------------------------------------------------------------------------
# 幂等 / 版本 / 失败重试
# ---------------------------------------------------------------------------

class IdempotencyFailureApiTest(ApiTestBase):
    def test_idempotency_order_replay_and_version_conflict(self) -> None:
        db = self.make_db()
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]

        start_action = self.action("start", 1)
        events = self.turn(client, lesson_id, start_action)
        snapshot = events[-1]["snapshot"]
        version = snapshot["version"]
        start_turn_id = events[0]["turn_id"]

        # 新 action_id + 旧 version -> 409 version_conflict + snapshot
        bad_version = self.turn(
            client,
            lesson_id,
            self.action("continue", version - 1),
            expected_status=409,
        )
        body = bad_version.json()
        self.assertEqual(body["error"]["code"], "version_conflict")
        self.assertFalse(body["error"]["retryable"])
        self.assertEqual(body["snapshot"]["version"], version)
        self.assertEqual(body["snapshot"]["prompt"], snapshot["prompt"])

        # 新 action 成功
        continue_action = self.action("continue", version)
        events = self.turn(client, lesson_id, continue_action)
        snapshot2 = events[-1]["snapshot"]
        version2 = snapshot2["version"]
        self.assertEqual(version2, version + 1)
        original_turn_id = events[0]["turn_id"]
        max_seq = max(e["seq"] for e in events)

        # completed action_id 重放：即使携带旧 expected_version 也是 200 回放流
        replay = self.turn(
            client,
            lesson_id,
            {
                "type": continue_action["type"],
                "action_id": continue_action["action_id"],
                "expected_version": version,  # 旧版本
            },
        )
        self.assertEqual(len(replay), 1)
        self.assertEqual(replay[0]["type"], "turn_completed")
        self.assertTrue(replay[0]["replayed"])
        self.assertEqual(replay[0]["turn_id"], original_turn_id)
        self.assertGreater(replay[0]["seq"], max_seq)
        self.assertEqual(replay[0]["snapshot"]["version"], version2)
        self.assertEqual(replay[0]["snapshot"]["prompt"], snapshot2["prompt"])
        self.assertNotIn("stream_started", [e["type"] for e in replay])
        self.assertEqual(self.state(client, lesson_id)["version"], version2)

        # start 的 action_id completed 重放（snapshot 为当前快照）
        start_replay = self.turn(client, lesson_id, start_action)
        self.assertEqual(len(start_replay), 1)
        self.assertEqual(start_replay[0]["type"], "turn_completed")
        self.assertTrue(start_replay[0]["replayed"])
        self.assertEqual(start_replay[0]["turn_id"], start_turn_id)
        self.assertEqual(start_replay[0]["snapshot"]["version"], version2)

    def test_start_action_replay_single_event(self) -> None:
        db = self.make_db()
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        action = self.action("start", 1)
        events = self.turn(client, lesson_id, action)
        turn_id = events[0]["turn_id"]
        snapshot = events[-1]["snapshot"]
        replay = self.turn(
            client, lesson_id, {**action, "expected_version": 1}
        )
        self.assertEqual([e["type"] for e in replay], ["turn_completed"])
        self.assertTrue(replay[0]["replayed"])
        self.assertEqual(replay[0]["turn_id"], turn_id)
        self.assertEqual(replay[0]["snapshot"]["version"], snapshot["version"])
        self.assertGreater(replay[0]["seq"], events[-1]["seq"])

    def test_turn_in_progress_via_running_row(self) -> None:
        db = self.make_db()
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        conn = sqlite3.connect(db)
        now = self.clock[0]
        conn.execute(
            "INSERT INTO turn_idempotency(tenant_id,lesson_session_id,action_id,turn_id,"
            "action_payload,status,created_at,updated_at) VALUES (1,1,'run1','t_run',?,0,?,?)",
            (json.dumps({"type": "start", "action_id": "run1", "expected_version": 1}), now, now),
        )
        conn.commit()
        conn.close()
        response = self.turn(
            client, lesson_id, self.action("start", 1), expected_status=409
        )
        body = response.json()["error"]
        self.assertEqual(body["code"], "turn_in_progress")
        self.assertTrue(body["retryable"])
        self.assertIn("retry_after_ms", body)
        response = self.turn(
            client,
            lesson_id,
            {"type": "start", "action_id": "run1", "expected_version": 1},
            expected_status=409,
        )
        self.assertEqual(response.json()["error"]["code"], "turn_in_progress")
        # 不存在/不属于自己的 lesson
        response = client.get("/api/lessons/les_999/state")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "lesson_not_found")
        response = client.post(
            "/api/lessons/not-a-lesson/turn",
            json={"action": self.action("start", 1)},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "lesson_not_found")
        response = client.get("/api/lessons/not-a-lesson/state")
        self.assertEqual(response.status_code, 404)

    def test_failed_turn_error_event_and_same_action_retry(self) -> None:
        db = self.make_db()
        control: dict[str, Any] = {
            "stream_calls": 0,
            "fail_calls": {1},
            "emit_chunk_before_fail": True,
        }

        def graph_builder(deps):
            from runtime.teaching.graph import build_graph

            return FailingGraph(build_graph(deps), control)

        app = self.make_app(db, graph_builder=graph_builder)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        action = self.action("start", 1)
        events = self.turn(client, lesson_id, action)
        types = [e["type"] for e in events]
        self.assertEqual(types[0], "turn_started")
        self.assertIn("stream_started", types)
        self.assertIn("stream_ended", types)
        self.assertIn("error", types)
        self.assertEqual(types[-1], "turn_completed")
        self.assertNotIn("prompt", types)
        error_event = next(e for e in events if e["type"] == "error")
        self.assertEqual(error_event["error"]["code"], "turn_failed")
        self.assertTrue(error_event["error"]["retryable"])
        snapshot = events[-1]["snapshot"]
        self.assertEqual(snapshot["version"], 1)
        self.assertIsNone(snapshot["prompt"])
        self.assertEqual(snapshot["timeline"], [])
        self.assertNotIn("replayed", events[-1])

        state = self.state(client, lesson_id)
        self.assertEqual(state["version"], 1)
        self.assertIsNone(state["prompt"])
        self.assertIsNone(state["in_progress_turn_id"])
        conn = sqlite3.connect(db)
        idem = conn.execute("SELECT status, final_version FROM turn_idempotency").fetchone()
        self.assertEqual(idem, (2, None))
        conn.close()

        # 同一 action_id 重执行成功
        retry_events = self.turn(client, lesson_id, action)
        self.assertEqual(retry_events[-1]["snapshot"]["version"], 2)
        idem_row = next(e for e in retry_events if e["type"] == "turn_completed")
        self.assertNotIn("replayed", idem_row)
        self.assertEqual(retry_events[0]["turn_id"], events[0]["turn_id"])

    def test_failed_retry_after_version_advanced_replays(self) -> None:
        db = self.make_db()
        control: dict[str, Any] = {"stream_calls": 0, "fail_calls": {2}}

        def graph_builder(deps):
            from runtime.teaching.graph import build_graph

            return FailingGraph(build_graph(deps), control)

        app = self.make_app(db, graph_builder=graph_builder)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        events = self.turn(client, lesson_id, self.action("start", 1))
        version = events[-1]["snapshot"]["version"]

        failed_action = self.action("continue", version)
        fail_events = self.turn(client, lesson_id, failed_action)
        self.assertIn("error", [e["type"] for e in fail_events])
        self.assertEqual(fail_events[-1]["snapshot"]["version"], version)

        # 另一个 action 推进版本
        other_events = self.turn(client, lesson_id, self.action("continue", version))
        new_version = other_events[-1]["snapshot"]["version"]
        self.assertEqual(new_version, version + 1)

        # 重试失败的 action_id：版本已推进 -> 回放当前快照，不再执行图
        calls_before = control["stream_calls"]
        replay = self.turn(client, lesson_id, failed_action)
        self.assertEqual(control["stream_calls"], calls_before)
        self.assertEqual([e["type"] for e in replay], ["turn_completed"])
        self.assertTrue(replay[0]["replayed"])
        self.assertEqual(replay[0]["snapshot"]["version"], new_version)
        self.assertEqual(self.state(client, lesson_id)["version"], new_version)


    def test_failed_commit_recovers_without_regrading(self) -> None:
        db = self.make_db()
        grader = FakeGrader(verdict=1, score=1.0, detail="正确")
        app = self.make_app(db, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        state, _ = self.advance_until(
            client, lesson_id, lambda p, s: p.get("stage") == "practice" and p["kind"] == "question"
        )
        version = state["version"]
        import infra.sqlite.repos as repos_mod

        original = repos_mod.SqliteBffRepo.commit_turn_success
        control = {"fail": True}

        def flaky(self, **kwargs):
            if control["fail"]:
                control["fail"] = False
                raise RuntimeError("injected commit failure")
            return original(self, **kwargs)

        repos_mod.SqliteBffRepo.commit_turn_success = flaky
        try:
            calls_before = len(grader.calls)
            action = self.action(
                "submit",
                version,
                input={"kind": "numeric", "values": {"R": "4", "P": "36", "W": "8640"}},
            )
            failed = self.turn(client, lesson_id, action)
            self.assertIn("error", [e["type"] for e in failed])
            self.assertEqual(failed[-1]["snapshot"]["version"], version)
            self.assertEqual(len(grader.calls), calls_before + 1)
            self.assertEqual(self.state(client, lesson_id)["version"], version)

            recovered = self.turn(client, lesson_id, action)
            self.assertEqual([e["type"] for e in recovered], ["turn_completed"])
            self.assertTrue(recovered[0]["replayed"])
            snap = recovered[0]["snapshot"]
            self.assertEqual(snap["version"], version + 1)
            self.assertEqual(snap["prompt"]["kind"], "feedback")
            self.assertEqual(snap["timeline"][-1]["kind"], "practice")
            # 不重新判分
            self.assertEqual(len(grader.calls), calls_before + 1)
        finally:
            repos_mod.SqliteBffRepo.commit_turn_success = original

        state = self.state(client, lesson_id)
        self.assertEqual(state["version"], version + 1)
        self.assertEqual(state["prompt"]["kind"], "feedback")
        self.assertEqual(state["timeline"][-1]["kind"], "practice")


class FeedbackGuidanceViewTest(unittest.TestCase):
    """view._practice_feedback_guidance 确定性规则单测（不经过图/LLM）。"""

    def _guidance(
        self,
        verdict: str,
        prompt: dict[str, Any],
        *,
        progress_row: dict[str, Any] | None = None,
    ) -> tuple[list[str], str]:
        builder = object.__new__(SnapshotBuilder)
        builder.student_id = 2
        builder.store = SimpleNamespace(
            repos=SimpleNamespace(
                progress=SimpleNamespace(
                    get=lambda student_id, kp_id: progress_row
                )
            )
        )
        return builder._practice_feedback_guidance(
            verdict, prompt, {"kp_id": "kp_1"}
        )

    def test_correct_support_messages_and_pass_conclusion(self) -> None:
        prompt = {
            "actions": [
                {"id": "continue"},
                {"id": "question"},
            ],
            "support": "independent",
            "mastery": {"level": 0.75, "threshold": 0.75, "evidence_n": 2},
        }
        known, next_step = self._guidance("correct", prompt)
        self.assertEqual(
            known, ["这道题你独立答对了。", "这个知识点已经达到通过标准。"]
        )
        self.assertEqual(next_step, "点「继续」进入下一步。")
        self.assertNotIn("0.75", "".join(known) + next_step)

        prompt["support"] = "hint"
        prompt["mastery"] = {"level": 0.5, "threshold": 0.75, "evidence_n": 2}
        known, _ = self._guidance("correct", prompt)
        self.assertEqual(known, ["你在提示的帮助下答对了，说明方法已经会了。"])

        prompt["support"] = "unknown"
        prompt["mastery"] = {"level": 0.0, "threshold": 0.0, "evidence_n": 0}
        known, _ = self._guidance("correct", prompt)
        self.assertEqual(known, ["这道题你答对了，做得不错。"])

    def test_incorrect_and_partial_mention_saved_answer_and_retry(self) -> None:
        prompt = {
            "actions": [
                {"id": "continue"},
                {"id": "retry"},
                {"id": "question"},
            ],
            "mastery": {"level": 0.3333, "threshold": 0.75, "evidence_n": 1},
        }
        known, next_step = self._guidance(
            "partial", prompt, progress_row={"correct_n": 1}
        )
        self.assertEqual(
            known,
            [
                "这次作答已经保存，不会扣掉你之前的正确记录。",
                "这个知识点你已经有过答对记录。",
            ],
        )
        self.assertIn("再试一次", next_step)
        self.assertIn("检查一步", next_step)

        prompt["actions"] = [{"id": "continue"}, {"id": "question"}]
        known, next_step = self._guidance(
            "incorrect", prompt, progress_row={"correct_n": 0}
        )
        self.assertEqual(known, ["这次作答已经保存，不会扣掉你之前的正确记录。"])
        self.assertIn("继续", next_step)
        self.assertNotIn("再试一次", next_step)

    def test_needs_judge_and_error_guidance(self) -> None:
        prompt = {"actions": [{"id": "continue"}, {"id": "retry"}, {"id": "question"}]}
        known, next_step = self._guidance("needs_judge", prompt)
        self.assertEqual(known, ["这次作答已经保存，不计分也不算答错。"])
        self.assertEqual(next_step, "点「再试一次」重新判分。")

        prompt["actions"] = [{"id": "continue"}, {"id": "question"}]
        known, next_step = self._guidance("error", prompt)
        self.assertEqual(known, ["这次作答已经保存，不计分也不算答错。"])
        self.assertEqual(next_step, "点「继续」，老师之后会复核。")
        for text in known + [next_step]:
            self.assertNotIn("阈值", text)
            self.assertNotIn("次数", text)


if __name__ == "__main__":
    unittest.main()
