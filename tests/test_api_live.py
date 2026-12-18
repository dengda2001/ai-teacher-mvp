"""实时 HTTP 测试：断连续跑、turn_in_progress、心跳、并发开课幂等。"""
from __future__ import annotations

import json
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from api.app import create_app
from tests.test_api_bff import ApiTestBase, FakeGrader, FakePlanner, FakeTeacher


class SlowTeacher(FakeTeacher):
    def __init__(self) -> None:
        super().__init__()
        self.gate = threading.Event()
        self.started = threading.Event()

    def explain_stream(self, kp, material, state, strategy, on_chunk):
        self.started.set()
        self.gate.wait(10)
        for chunk in self.explain_chunks:
            on_chunk(chunk)
        return Explanation_factory("".join(self.explain_chunks))


def Explanation_factory(text: str):
    from runtime.teaching.contracts import Explanation

    return Explanation(text=text)


class LiveApiTest(ApiTestBase):
    def setUp(self) -> None:
        super().setUp()
        self.teacher = SlowTeacher()
        self.db = self.make_db(credits=10)
        self.app = self.make_app(
            self.db,
            teacher=self.teacher,
            grader=FakeGrader(),
            planner=FakePlanner(),
        )
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        self._sock = sock
        self.port = sock.getsockname()[1]
        self.server = uvicorn.Server(
            uvicorn.Config(self.app, log_level="critical", lifespan="off")
        )
        self._thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        self._thread.start()
        deadline = time.time() + 5
        while not getattr(self.server, "started", False) and time.time() < deadline:
            time.sleep(0.02)
        self.client = httpx.Client(
            base_url=f"http://127.0.0.1:{self.port}", timeout=10.0
        )
        self.login_live(self.client)

    def tearDown(self) -> None:
        try:
            self.client.close()
        except Exception:
            pass
        self.teacher.gate.set()
        self.server.should_exit = True
        self._thread.join(timeout=5)
        try:
            self._sock.close()
        except Exception:
            pass
        super().tearDown()

    def login_live(self, client: httpx.Client) -> None:
        response = client.post("/api/auth/dev-login", json={})
        self.assertEqual(response.status_code, 200, response.text)

    def open_live(self) -> dict[str, Any]:
        response = self.client.post("/api/lessons", json={})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_disconnect_turn_continues_and_state_recovers(self) -> None:
        opened = self.open_live()
        lesson_id = opened["lesson_id"]
        action = self.action("start", 1)
        turn_id = None
        with self.client.stream(
            "POST",
            f"/api/lessons/{lesson_id}/turn",
            json={"action": action},
        ) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("text/event-stream", response.headers.get("content-type", ""))
            for line in response.iter_lines():
                if line.startswith("data: "):
                    event = json.loads(line[6:])
                    if event["type"] == "turn_started":
                        turn_id = event["turn_id"]
                        break
        # 连接已提前关闭；turn 仍在服务端继续
        self.assertTrue(self.teacher.started.wait(2))
        self.assertIsNotNone(turn_id)
        state = self.client.get(f"/api/lessons/{lesson_id}/state").json()
        self.assertEqual(state["version"], 1)
        self.assertIsNone(state["prompt"])
        self.assertEqual(state["in_progress_turn_id"], turn_id)

        # 运行中：同 action_id 或不同 action_id 都是 409 turn_in_progress
        same = self.client.post(
            f"/api/lessons/{lesson_id}/turn", json={"action": action}
        )
        self.assertEqual(same.status_code, 409)
        self.assertEqual(same.json()["error"]["code"], "turn_in_progress")
        self.assertTrue(same.json()["error"]["retryable"])
        self.assertIn("retry_after_ms", same.json()["error"])
        other = self.client.post(
            f"/api/lessons/{lesson_id}/turn",
            json={"action": self.action("start", 1)},
        )
        self.assertEqual(other.status_code, 409)
        self.assertEqual(other.json()["error"]["code"], "turn_in_progress")

        # 放行；轮询 state 直到 in_progress_turn_id 变 null
        self.teacher.gate.set()
        deadline = time.time() + 5
        state = self.client.get(f"/api/lessons/{lesson_id}/state").json()
        while state["in_progress_turn_id"] is not None and time.time() < deadline:
            time.sleep(0.05)
            state = self.client.get(f"/api/lessons/{lesson_id}/state").json()
        self.assertIsNone(state["in_progress_turn_id"])
        self.assertEqual(state["version"], 2)
        self.assertEqual(state["prompt"]["kind"], "continue")
        self.assertEqual(len(state["timeline"]), 1)
        self.assertEqual(state["timeline"][0]["text"], "讲解第一段。讲解第二段。")

        # 重试同一 action_id 得到回放流
        replay = self.client.post(
            f"/api/lessons/{lesson_id}/turn", json={"action": action}
        )
        self.assertEqual(replay.status_code, 200)
        self.assertIn("text/event-stream", replay.headers.get("content-type", ""))
        events = self.parse_sse(replay.text)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["type"], "turn_completed")
        self.assertTrue(events[0]["replayed"])
        self.assertEqual(events[0]["turn_id"], turn_id)
        self.assertEqual(events[0]["snapshot"]["version"], 2)

    def test_sse_heartbeat_ping_while_slow(self) -> None:
        opened = self.open_live()
        lesson_id = opened["lesson_id"]
        heard_ping = False
        completed = False
        with self.client.stream(
            "POST",
            f"/api/lessons/{lesson_id}/turn",
            json={"action": self.action("start", 1)},
        ) as response:
            self.assertEqual(response.status_code, 200)
            for line in response.iter_lines():
                if line == ": ping":
                    heard_ping = True
                    self.teacher.gate.set()
                if line == "event: turn_completed":
                    completed = True
                    break
        self.assertTrue(heard_ping)
        self.assertTrue(completed)

    def test_concurrent_open_lesson_no_double_charge(self) -> None:
        cookies = self.client.cookies
        barrier = threading.Barrier(2)
        results: list[httpx.Response] = []
        lock = threading.Lock()

        def worker() -> None:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{self.port}",
                cookies=cookies,
                timeout=10.0,
            ) as client:
                barrier.wait()
                response = client.post("/api/lessons", json={"chapter_id": "ch23"})
                with lock:
                    results.append(response)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(len(results), 2)
        for response in results:
            self.assertEqual(response.status_code, 200, response.text)
        bodies = [response.json() for response in results]
        self.assertEqual(sorted(body["created"] for body in bodies), [False, True])
        self.assertEqual(bodies[0]["lesson_id"], bodies[1]["lesson_id"])

        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM lesson_session").fetchone()[0], 1)
        txns = conn.execute(
            "SELECT delta, reason FROM credit_txn WHERE reason=2"
        ).fetchall()
        self.assertEqual(txns, [(-1, 2)])
        balance = conn.execute("SELECT SUM(delta) FROM credit_txn WHERE student_id=2").fetchone()[0]
        self.assertEqual(balance, 9)
        conn.close()


if __name__ == "__main__":
    unittest.main()
