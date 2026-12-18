"""review_grade 节点测试：source=2、不更新 kp_progress、推进 review_index、进入 feedback 闸门。"""
from __future__ import annotations

import unittest
from typing import Any

from domain.enums import AnswerSource, Verdict
from domain.repositories import Repos
from runtime.teaching.contracts import GradeResult, RunContext
from runtime.teaching.nodes import review_grade


class FakeItemRepo:
    def __init__(self, ids: set[int]) -> None:
        self.ids = ids

    def by_version_id(self, item_version_id: int) -> dict[str, Any] | None:
        if item_version_id not in self.ids:
            return None
        return {"item_version_id": item_version_id, "stem": "review"}


class FakeAnswerRepo:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def insert(self, **fields: Any) -> int:
        if any(row["submission_id"] == fields["submission_id"] for row in self.rows):
            return 0
        self.rows.append(fields)
        return len(self.rows)


def make_repos(items: FakeItemRepo, answers: FakeAnswerRepo) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=None,       # review_grade 不应碰 kp_progress
        items=items,
        content=None,
        answers=answers,
        memory=None,
        events=None,
    )


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="review_grade",
        purpose="review_grade",
    )


def make_state(**overrides: Any) -> dict[str, Any]:
    state = {
        "tenant_id": 1,
        "student_id": 2,
        "lesson_session_id": 10,
        "review_items": [11, 12],
        "review_index": 0,
        "cycle": 0,
        "strategy": 0,
        "submission": {"answer": {"P": "36"}, "think_s": 3.0},
    }
    state.update(overrides)
    return state


class ReviewGradeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.items = FakeItemRepo({11, 12})
        self.answers = FakeAnswerRepo()
        self.repos = make_repos(self.items, self.answers)

    def test_more_items_routes_to_review_feedback_gate(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.CORRECT, score=1.0, detail="OK")

        cmd = review_grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            now_ms=1000,
        )
        self.assertEqual(cmd.goto, "student_turn")
        self.assertEqual(cmd.update["last_node"], "review_feedback")
        self.assertEqual(cmd.update["review_index"], 1)
        self.assertFalse(cmd.update["review_done"])
        self.assertFalse(cmd.update["review_timeout"])
        self.assertEqual(self.answers.rows[0]["source"], AnswerSource.DIAGNOSTIC)
        self.assertEqual(self.answers.rows[0]["attempt_no"], 1)
        self.assertIsNone(cmd.update["submission"])
        self.assertEqual(cmd.update["last_feedback"], "OK")
        self.assertEqual(cmd.update["last_submission"]["answer"], {"P": "36"})
        self.assertEqual(
            cmd.update["review_result"],
            {
                "item_version_id": 11,
                "verdict": int(Verdict.CORRECT),
                "score": 1.0,
                "detail": "OK",
                "feedback": "OK",
                "index": 0,
                "total": 2,
                "has_more": True,
            },
        )

    def test_last_item_routes_to_review_feedback_gate(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.CORRECT, score=1.0)

        cmd = review_grade(
            make_state(review_index=1),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            now_ms=1000,
        )
        self.assertEqual(cmd.goto, "student_turn")
        self.assertEqual(cmd.update["last_node"], "review_feedback")
        self.assertEqual(cmd.update["review_index"], 2)
        self.assertTrue(cmd.update["review_done"])
        self.assertFalse(cmd.update["review_timeout"])
        self.assertFalse(cmd.update["review_result"]["has_more"])
        self.assertEqual(cmd.update["review_result"]["index"], 1)
        self.assertEqual(cmd.update["review_result"]["total"], 2)

    def test_partial_and_needs_judge_still_write_answer(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.NEEDS_JUDGE, score=None)

        review_grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            now_ms=1000,
        )
        self.assertEqual(self.answers.rows[0]["verdict"], Verdict.NEEDS_JUDGE)
        self.assertEqual(self.answers.rows[0]["source"], AnswerSource.DIAGNOSTIC)

    def test_missing_submission_raises(self) -> None:
        with self.assertRaises(ValueError):
            review_grade(
                make_state(submission=None),  # type: ignore[arg-type]
                repos=self.repos,
                ctx=make_ctx(),
                grader=lambda item, submitted: GradeResult(verdict=1),
                now_ms=1000,
            )

    def test_missing_item_raises(self) -> None:
        with self.assertRaises(RuntimeError):
            review_grade(
                make_state(review_items=[999]),  # type: ignore[arg-type]
                repos=self.repos,
                ctx=make_ctx(),
                grader=lambda item, submitted: GradeResult(verdict=1),
                now_ms=1000,
            )

    def test_no_more_index_goes_to_explain(self) -> None:
        cmd = review_grade(
            make_state(review_index=2),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=lambda item, submitted: GradeResult(verdict=1),
            now_ms=1000,
        )
        self.assertEqual(cmd.goto, "review_end")
        self.assertTrue(cmd.update["review_done"])
        self.assertIsNone(cmd.update["review_result"])
        self.assertIsNone(cmd.update["current_item_version_id"])


if __name__ == "__main__":
    unittest.main()
