"""图级回归：40 分钟时间盒与 interrupt 前持久化 current_item_version_id。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.seed import seed_ch23
from domain.enums import (
    EventName,
    LessonEndReason,
    LessonStatus,
    MemoryKind,
)
from infra.sqlite import open_store
from runtime.teaching.contracts import Explanation, GradeResult, RunContext
from runtime.teaching.graph import GraphDeps, build_graph


class FakeTeacher:
    def explain(self, kp, material, state, strategy):
        return Explanation(text="explain")

    def explain_stream(self, kp, material, state, strategy, on_chunk):
        on_chunk("explain")
        return Explanation(text="explain")

    def feedback(self, item, submitted, result, *, trace_id=None):
        return "feedback"

    def answer(self, question, kp, material, state):
        return "answer"

    def answer_stream(self, question, kp, material, state, on_chunk):
        on_chunk("answer")
        return "answer"


class FakePlanner:
    def plan_segments(self, kp, material, state, strategy):
        blocks = material.get("blocks") or []
        groups = [blocks[i : i + 3] for i in range(0, len(blocks), 3)]
        return [
            {
                "segment_id": f"seg:{index}",
                "title": f"segment {index}",
                "block_ids": [int(block["id"]) for block in group],
                "goal": "cover blocks",
            }
            for index, group in enumerate(groups[:4])
        ]


class FakeGrader:
    def __call__(self, item, submitted, *, trace_id=None):
        return GradeResult(verdict=1, score=1.0, detail="ok")


class GraphTimeboxCheckpointTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "ch23.sqlite"
        seed_ch23(self.db)
        self.store = open_store(self.db)
        self.repos = self.store.repos

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _make_graph(self, start_ms: int, ends_ms: int, now_box: list[int]):
        session_id = self.repos.sessions.create(
            tenant_id=1,
            student_id=2,
            product_id=1,
            chapter_id=1,
            time_budget_s=60,
            credits_charged=1,
            started_at=start_ms,
            ends_at=ends_ms,
        )
        ctx = RunContext(
            trace_id="trace-graph-test",
            thread_id=f"2:1:{session_id}",
            lesson_session_id=session_id,
            kp_id=None,
            step="graph",
            purpose="graph_test",
        )
        graph = build_graph(
            GraphDeps(
                repos=self.repos,
                ctx=ctx,
                teacher=FakeTeacher(),  # type: ignore[arg-type]
                grader=FakeGrader(),
                planner=FakePlanner(),  # type: ignore[arg-type]
                now_fn=lambda: now_box[0],
                checkpointer=InMemorySaver(),
            )
        )
        config = {"configurable": {"thread_id": ctx.thread_id}}
        return session_id, graph, config

    def test_time_up_on_resume_goes_to_summary_without_example_or_practice(self) -> None:
        start_ms = 2_000_000_000_000
        ends_ms = start_ms + 60_000
        now_box = [start_ms + 1_000]
        session_id, graph, config = self._make_graph(start_ms, ends_ms, now_box)
        out = graph.invoke(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1}, config=config
        )
        self.assertTrue(out.get("__interrupt__"))
        payload = out["__interrupt__"][0].value
        self.assertEqual(payload["type"], "student_turn")

        # 等待期间课堂到点：resume 必须直接 summary，不再出例题/练习。
        now_box[0] = ends_ms + 1
        out = graph.invoke(Command(resume={"type": "continue"}), config=config)
        self.assertFalse(out.get("__interrupt__"))
        session = self.repos.sessions.get(session_id)
        self.assertEqual(session["status"], int(LessonStatus.ENDED))
        self.assertEqual(session["ended_reason"], int(LessonEndReason.TIMEOUT))
        answers = self.store.conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0]
        self.assertEqual(answers, 0)
        events = self.store.conn.execute("SELECT name FROM event").fetchall()
        self.assertIn(int(EventName.LESSON_TIMEOUT), [row["name"] for row in events])

    def _assert_timeout_settled(self, session_id: int) -> None:
        session = self.repos.sessions.get(session_id)
        self.assertEqual(session["status"], int(LessonStatus.ENDED))
        self.assertEqual(session["ended_reason"], int(LessonEndReason.TIMEOUT))
        events = self.store.conn.execute(
            "SELECT name FROM event WHERE lesson_session_id=? ORDER BY id",
            (session_id,),
        ).fetchall()
        names = [row["name"] for row in events]
        self.assertIn(int(EventName.LESSON_TIMEOUT), names)
        memories = self.repos.memory.list(
            2, kind=int(MemoryKind.LESSON_SUMMARY)
        )
        self.assertTrue(
            any(
                row["memory_key"] == f"lesson_summary:{session_id}"
                for row in memories
            ),
            f"期望 lesson_summary memory，实际 {memories}",
        )
        answers = self.store.conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0]
        self.assertEqual(answers, 0)

    def test_overdue_active_lesson_begin_routes_to_summary_without_raising(self) -> None:
        start_ms = 2_000_000_000_000
        ends_ms = start_ms + 60_000
        # 已超过 40 分钟 + 60s grace：仍必须能加载并结算，而不是静默 expired。
        now_box = [ends_ms + 61_000]
        session_id, graph, config = self._make_graph(start_ms, ends_ms, now_box)

        overdue = self.repos.sessions.get_active(2, 1)
        self.assertIsNotNone(overdue)
        self.assertEqual(overdue["id"], session_id)

        out = graph.invoke(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1}, config=config
        )
        self.assertFalse(out.get("__interrupt__"))
        self._assert_timeout_settled(session_id)
        self.assertIsNone(self.repos.sessions.get_active(2, 1))

    def test_overdue_active_lesson_resume_continue_settles_via_summary(self) -> None:
        start_ms = 2_000_000_000_000
        ends_ms = start_ms + 60_000
        now_box = [start_ms + 1_000]
        session_id, graph, config = self._make_graph(start_ms, ends_ms, now_box)
        out = graph.invoke(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1}, config=config
        )
        payload = out["__interrupt__"][0].value
        self.assertEqual(payload["type"], "student_turn")

        # 等待期间超过 deadline 且超过 60s grace；continue 仍走 summary 结算。
        now_box[0] = ends_ms + 61_000
        self.assertIsNotNone(self.repos.sessions.get_active(2, 1))
        out = graph.invoke(Command(resume={"type": "continue"}), config=config)
        self.assertFalse(out.get("__interrupt__"))
        self._assert_timeout_settled(session_id)

    def test_current_item_version_id_is_persisted_before_example_and_practice_interrupts(self) -> None:
        start_ms = 2_000_000_000_000
        ends_ms = start_ms + 3_000_000
        now_box = [start_ms + 1_000]
        _, graph, config = self._make_graph(start_ms, ends_ms, now_box)
        out = graph.invoke(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1}, config=config
        )
        seen_example = False
        seen_practice = False
        for _ in range(80):
            if not out.get("__interrupt__"):
                break
            payload = out["__interrupt__"][0].value
            kind = payload.get("type") if isinstance(payload, dict) else None
            if kind in ("example_question", "practice_question"):
                state_values = graph.get_state(config).values
                self.assertEqual(
                    int(state_values.get("current_item_version_id")),
                    int(payload["q_id"]),
                    f"{kind} interrupt 前未持久化 current_item_version_id",
                )
                if kind == "example_question":
                    seen_example = True
                    event = {"type": "skip"}
                else:
                    seen_practice = True
                    fields = payload.get("fields") or []
                    if int(payload.get("answer_type", 3)) == 0:
                        event = {
                            "type": "submit",
                            "answer": {str(field["key"]): "0" for field in fields},
                        }
                    else:
                        event = {"type": "submit", "answer": "fake"}
                    out = graph.invoke(Command(resume=event), config=config)
                    break
            elif kind == "student_turn":
                event = {"type": "continue"}
            else:
                event = {"type": "continue"}
            out = graph.invoke(Command(resume=event), config=config)
        self.assertTrue(seen_example)
        self.assertTrue(seen_practice)


if __name__ == "__main__":
    unittest.main()
