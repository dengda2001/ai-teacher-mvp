"""review 节点测试：用显式 event 避开真实 interrupt。"""
from __future__ import annotations

import unittest
from typing import Any

from domain.repositories import Repos
from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import review


class FakeItemRepo:
    def __init__(self, items: dict[int, dict[str, Any]]) -> None:
        self.items = items
        self.calls: list[int] = []

    def by_version_id(self, item_version_id: int) -> dict[str, Any] | None:
        self.calls.append(item_version_id)
        return self.items.get(item_version_id)


def make_repos(items: FakeItemRepo) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=None,
        items=items,
        content=None,
        answers=None,
        memory=None,
        events=None,
    )


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="review",
        purpose="review",
    )


class ReviewTest(unittest.TestCase):
    def setUp(self) -> None:
        self.items = FakeItemRepo(
            {
                11: {
                    "stem": "What is P?",
                    "answer_type": 0,
                    "answer_spec": {"fields": [{"key": "P"}]},
                }
            }
        )

    def test_submit_routes_to_review_grade(self) -> None:
        cmd = review(
            {  # type: ignore[arg-type]
                "student_id": 2,
                "chapter_id": 1,
                "review_items": [11, 12],
                "review_index": 0,
                "review_deadline_ms": 2000,
            },
            repos=make_repos(self.items),
            ctx=make_ctx(),
            now_ms=1000,
            event={"type": "submit", "answer": {"P": "36"}},
        )
        self.assertEqual(cmd.goto, "review_grade")
        self.assertEqual(cmd.update["submission"]["type"], "submit")
        self.assertFalse(cmd.update["review_timeout"])

    def test_question_routes_to_student_turn(self) -> None:
        cmd = review(
            {  # type: ignore[arg-type]
                "student_id": 2,
                "chapter_id": 1,
                "review_items": [11],
                "review_index": 0,
                "review_deadline_ms": 2000,
            },
            repos=make_repos(self.items),
            ctx=make_ctx(),
            now_ms=1000,
            event={"type": "question", "text": "why divide by 2?"},
        )
        self.assertEqual(cmd.goto, "student_turn")
        self.assertEqual(cmd.update["last_node"], "review")
        self.assertEqual(cmd.update["pending_question"], "why divide by 2?")

    def test_timeout_goes_to_explain_not_summary(self) -> None:
        cmd = review(
            {  # type: ignore[arg-type]
                "student_id": 2,
                "chapter_id": 1,
                "review_items": [11, 12],
                "review_index": 0,
                "review_deadline_ms": 2000,
            },
            repos=make_repos(self.items),
            ctx=make_ctx(),
            now_ms=2000,
        )
        self.assertEqual(cmd.goto, "review_end")
        self.assertTrue(cmd.update["review_done"])
        self.assertTrue(cmd.update["review_timeout"])
        self.assertIn("先回顾", cmd.update["last_feedback"])

    def test_no_items_goes_to_explain(self) -> None:
        cmd = review(
            {  # type: ignore[arg-type]
                "student_id": 2,
                "chapter_id": 1,
                "review_items": [],
                "review_index": 0,
            },
            repos=make_repos(self.items),
            ctx=make_ctx(),
            now_ms=1000,
        )
        self.assertEqual(cmd.goto, "review_end")
        self.assertTrue(cmd.update["review_done"])
        self.assertFalse(cmd.update["review_timeout"])

    def test_first_entry_sets_five_minute_deadline(self) -> None:
        cmd = review(
            {  # type: ignore[arg-type]
                "student_id": 2,
                "chapter_id": 1,
                "review_items": [11],
                "review_index": 0,
            },
            repos=make_repos(self.items),
            ctx=make_ctx(),
            now_ms=1000,
            event={"type": "submit", "answer": {"P": "36"}},
        )
        self.assertEqual(cmd.update["review_deadline_ms"], 1000 + 5 * 60 * 1000)

    def test_missing_item_goes_to_explain(self) -> None:
        cmd = review(
            {  # type: ignore[arg-type]
                "student_id": 2,
                "chapter_id": 1,
                "review_items": [999],
                "review_index": 0,
                "review_deadline_ms": 2000,
            },
            repos=make_repos(self.items),
            ctx=make_ctx(),
            now_ms=1000,
        )
        self.assertEqual(cmd.goto, "review_end")
        self.assertTrue(cmd.update["review_done"])

    def test_unknown_event_raises(self) -> None:
        with self.assertRaises(ValueError):
            review(
                {  # type: ignore[arg-type]
                    "student_id": 2,
                    "chapter_id": 1,
                    "review_items": [11],
                    "review_index": 0,
                    "review_deadline_ms": 2000,
                },
                repos=make_repos(self.items),
                ctx=make_ctx(),
                now_ms=1000,
                event={"type": "hint"},
            )


    def test_first_entry_persists_item_before_interrupt(self) -> None:
        cmd = review(
            {  # type: ignore[arg-type]
                "student_id": 2,
                "chapter_id": 1,
                "review_items": [11],
                "review_index": 0,
                "review_deadline_ms": 2000,
            },
            repos=make_repos(self.items),
            ctx=make_ctx(),
            now_ms=1000,
            event=None,
        )
        self.assertEqual(cmd.goto, "review")
        self.assertEqual(cmd.update["current_item_version_id"], 11)


if __name__ == "__main__":
    unittest.main()
