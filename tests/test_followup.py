"""followup_agent 测试：流式回答、清 pending、可见性标记、fallback。"""
from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import patch

from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import followup_agent


class FakeTeacher:
    def __init__(self, *, fail: bool = False, stream: bool = True) -> None:
        self.fail = fail
        self.seen_state: dict[str, Any] | None = None
        if not stream:
            self.answer_stream = None  # type: ignore[assignment]

    def answer(
        self,
        question: str,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
    ) -> str:
        self.seen_state = state
        if self.fail:
            raise RuntimeError("timeout")
        return "plain answer"

    def answer_stream(
        self,
        question: str,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        on_chunk: Any,
    ) -> str:
        self.seen_state = state
        if self.fail:
            raise RuntimeError("timeout")
        on_chunk("part1")
        on_chunk(" part2")
        return "part1 part2"


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="followup",
        purpose="followup",
    )


def make_state(**overrides: Any) -> dict[str, Any]:
    state = {
        "pending_question": "why divide by 2?",
        "last_node": "practice",
        "context_pack": {"kp": {"id": 1, "title": "Heat"}},
        "last_feedback": None,
    }
    state.update(overrides)
    return state


class FollowupTest(unittest.TestCase):
    def test_streams_answer_and_clears_pending(self) -> None:
        events: list[dict[str, Any]] = []
        teacher = FakeTeacher()
        with patch(
            "runtime.teaching.nodes.get_stream_writer",
            return_value=events.append,
        ):
            cmd = followup_agent(
                make_state(),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                teacher=teacher,  # type: ignore[arg-type]
            )
        self.assertEqual(cmd.goto, "practice")
        self.assertIsNone(cmd.update["pending_question"])
        self.assertEqual(cmd.update["messages"][0].content, "part1 part2")
        self.assertEqual(events[0]["type"], "followup_chunk")
        self.assertTrue(teacher.seen_state["last_node"] == "practice")

    def test_after_feedback_visibility_marked(self) -> None:
        for last_node in ("grade", "review_feedback"):
            with self.subTest(last_node=last_node):
                events: list[dict[str, Any]] = []
                with patch(
                    "runtime.teaching.nodes.get_stream_writer",
                    return_value=events.append,
                ):
                    cmd = followup_agent(
                        make_state(last_node=last_node),  # type: ignore[arg-type]
                        repos=None,  # type: ignore[arg-type]
                        ctx=make_ctx(),
                        teacher=FakeTeacher(),  # type: ignore[arg-type]
                    )
                meta = cmd.update["messages"][0].response_metadata["meta"]
                self.assertFalse(meta["before_answer"])
                self.assertEqual(meta["last_node"], last_node)
                self.assertEqual(cmd.goto, "student_turn")

    def test_reenter_stages_and_gate_targets(self) -> None:
        cases = {
            "review": "review",
            "worked_example": "worked_example",
            "practice": "practice",
            "explain_kp": "student_turn",
            "grade": "student_turn",
            "review_feedback": "student_turn",
            None: "student_turn",
            "wat": "student_turn",
        }
        for last_node, expected in cases.items():
            with self.subTest(last_node=last_node):
                cmd = followup_agent(
                    make_state(last_node=last_node),  # type: ignore[arg-type]
                    repos=None,  # type: ignore[arg-type]
                    ctx=make_ctx(),
                    teacher=FakeTeacher(),  # type: ignore[arg-type]
                )
                self.assertEqual(cmd.goto, expected)
                self.assertIsNone(cmd.update["pending_question"])

    def test_teacher_failure_falls_back(self) -> None:
        events: list[dict[str, Any]] = []
        with patch(
            "runtime.teaching.nodes.get_stream_writer",
            return_value=events.append,
        ):
            cmd = followup_agent(
                make_state(),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                teacher=FakeTeacher(fail=True),  # type: ignore[arg-type]
            )
        self.assertIn("暂时没法回答", cmd.update["messages"][0].content)
        self.assertTrue(events)

    def test_no_pending_question_routes_by_last_node(self) -> None:
        cmd = followup_agent(
            make_state(pending_question=None),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            teacher=FakeTeacher(),  # type: ignore[arg-type]
        )
        self.assertEqual(cmd.goto, "practice")
        self.assertIsNone(cmd.update["pending_question"])

        cmd = followup_agent(
            make_state(pending_question=None, last_node="grade"),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            teacher=FakeTeacher(),  # type: ignore[arg-type]
        )
        self.assertEqual(cmd.goto, "student_turn")
        self.assertIsNone(cmd.update["pending_question"])

    def test_non_stream_teacher(self) -> None:
        events: list[dict[str, Any]] = []
        with patch(
            "runtime.teaching.nodes.get_stream_writer",
            return_value=events.append,
        ):
            cmd = followup_agent(
                make_state(),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                teacher=FakeTeacher(stream=False),  # type: ignore[arg-type]
            )
        self.assertEqual(cmd.update["messages"][0].content, "plain answer")
        self.assertEqual(events[0]["text"], "plain answer")


if __name__ == "__main__":
    unittest.main()
