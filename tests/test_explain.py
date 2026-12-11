"""explain_kp 测试：流式 chunk、最终 message、fallback。"""
from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import patch

from runtime.teaching.contracts import Explanation, RunContext
from runtime.teaching.nodes import explain_kp


class FakeTeacher:
    def __init__(self, *, fail: bool = False, stream: bool = True) -> None:
        self.fail = fail
        self.stream = stream
        self.seen_state: dict[str, Any] | None = None
        if not stream:
            # 模拟只实现 explain、没有 explain_stream 的 Teacher
            self.explain_stream = None  # type: ignore[assignment]

    def explain(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
    ) -> Explanation:
        self.seen_state = state
        if self.fail:
            raise RuntimeError("llm timeout")
        return Explanation(text="non-stream", strategy=strategy)

    def explain_stream(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
        on_chunk: Any,
    ) -> Explanation:
        self.seen_state = state
        if self.fail:
            raise RuntimeError("llm timeout")
        on_chunk("hello")
        on_chunk(" world")
        return Explanation(text="hello world", strategy=strategy)


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="explain",
        purpose="explain",
    )


def make_state(*, review_timeout: bool = False) -> dict[str, Any]:
    return {
        "student_id": 2,
        "chapter_id": 1,
        "kp_id": 1,
        "strategy": 1,
        "review_timeout": review_timeout,
        "context_pack": {
            "kp": {"id": 1, "title": "Heat"},
            "blocks": [],
            "equations": [],
            "visuals": [],
        },
        "memory_pack": {"kp_id": 1, "entries": []},
    }


class ExplainTest(unittest.TestCase):
    def test_streams_chunks_and_stores_message(self) -> None:
        events: list[dict[str, Any]] = []
        teacher = FakeTeacher()
        with patch(
            "runtime.teaching.nodes.get_stream_writer",
            return_value=events.append,
        ):
            out = explain_kp(
                make_state(),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                teacher=teacher,  # type: ignore[arg-type]
            )

        self.assertEqual(
            events,
            [
                {
                    "type": "explain_chunk",
                    "node": "explain_kp",
                    "segment_index": 0,
                    "segment_id": "seg:0",
                    "text": "hello",
                },
                {
                    "type": "explain_chunk",
                    "node": "explain_kp",
                    "segment_index": 0,
                    "segment_id": "seg:0",
                    "text": " world",
                },
            ],
        )
        self.assertEqual(out["messages"][0].content, "hello world")
        self.assertEqual(out["last_node"], "explain_kp")
        self.assertFalse(out["review_timeout"])
        self.assertTrue(out["explain_done"])  # fallback 只有一段

    def test_review_timeout_is_passed_and_consumed(self) -> None:
        teacher = FakeTeacher()
        with patch(
            "runtime.teaching.nodes.get_stream_writer",
            return_value=lambda event: None,
        ):
            out = explain_kp(
                make_state(review_timeout=True),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                teacher=teacher,  # type: ignore[arg-type]
            )
        self.assertTrue(teacher.seen_state["review_timeout"])
        self.assertFalse(out["review_timeout"])

    def test_llm_failure_falls_back(self) -> None:
        events: list[dict[str, Any]] = []
        with patch(
            "runtime.teaching.nodes.get_stream_writer",
            return_value=events.append,
        ):
            out = explain_kp(
                make_state(),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                teacher=FakeTeacher(fail=True),  # type: ignore[arg-type]
            )
        self.assertIn("Heat", out["messages"][0].content)
        self.assertTrue(events)
        self.assertEqual(events[0]["type"], "explain_chunk")

    def test_done_state_skips_to_worked_example(self) -> None:
        out = explain_kp(
            {"explain_done": True},  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            teacher=FakeTeacher(),  # type: ignore[arg-type]
        )
        self.assertEqual(out.goto, "worked_example")

    def test_non_stream_teacher_still_emits_one_chunk(self) -> None:
        events: list[dict[str, Any]] = []
        with patch(
            "runtime.teaching.nodes.get_stream_writer",
            return_value=events.append,
        ):
            out = explain_kp(
                make_state(),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                teacher=FakeTeacher(stream=False),  # type: ignore[arg-type]
            )
        self.assertEqual(out["messages"][0].content, "non-stream")
        self.assertEqual(events[0]["text"], "non-stream")


if __name__ == "__main__":
    unittest.main()
