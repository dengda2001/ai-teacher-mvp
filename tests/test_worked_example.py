"""worked_example / example_grade / example_solution 测试。"""
from __future__ import annotations

import unittest
from typing import Any

from domain.enums import ItemPurpose
from domain.repositories import Repos
from runtime.teaching.contracts import GradeResult, RunContext
from runtime.teaching.nodes import example_grade, example_solution, worked_example


class FakeItemRepo:
    def __init__(self, items: dict[int, dict[str, Any]]) -> None:
        self.items = items

    def approved_for_kp(
        self, kp_id: int, purpose: ItemPurpose | None = None
    ) -> list[dict[str, Any]]:
        return list(self.items.values())

    def by_version_id(self, item_version_id: int) -> dict[str, Any] | None:
        return self.items.get(item_version_id)


def make_repos(items: FakeItemRepo) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=None,       # 例题不更新 kp_progress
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
        step="worked_example",
        purpose="worked_example",
    )


def make_items() -> FakeItemRepo:
    return FakeItemRepo(
        {
            11: {
                "item_version_id": 11,
                "item_id": 1,
                "stem": "Example?",
                "answer_type": 0,
                "answer_spec": {"fields": [{"key": "P"}]},
                "solution_steps": '["step one", "step two"]',
                "explanation": "Use P=IV",
                "answer": "36",
            }
        }
    )


def make_state(**overrides: Any) -> dict[str, Any]:
    state = {
        "kp_id": 1,
        "current_item_version_id": None,
        "submission": None,
        "example_result": None,
        "context_pack": {
            "examples": [{"item_version_id": 11, "stem": "Example?"}]
        },
    }
    state.update(overrides)
    return state


class WorkedExampleTest(unittest.TestCase):
    def test_submit_routes_to_example_grade(self) -> None:
        cmd = worked_example(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event={"type": "submit", "answer": "36"},
        )
        self.assertEqual(cmd.goto, "example_grade")
        self.assertEqual(cmd.update["current_item_version_id"], 11)
        self.assertEqual(cmd.update["submission"]["type"], "submit")

    def test_skip_routes_to_solution(self) -> None:
        cmd = worked_example(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event={"type": "skip"},
        )
        self.assertEqual(cmd.goto, "example_solution")
        self.assertIsNone(cmd.update["submission"])

    def test_question_routes_to_student_turn(self) -> None:
        cmd = worked_example(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event={"type": "question", "text": "why?"},
        )
        self.assertEqual(cmd.goto, "student_turn")
        self.assertEqual(cmd.update["last_node"], "worked_example")
        self.assertEqual(cmd.update["pending_question"], "why?")

    def test_no_example_goes_to_practice(self) -> None:
        cmd = worked_example(
            make_state(context_pack={"examples": []}),  # type: ignore[arg-type]
            repos=make_repos(FakeItemRepo({})),
            ctx=make_ctx(),
        )
        self.assertEqual(cmd.goto, "practice")


    def test_replan_cycle_skips_worked_example_to_practice(self) -> None:
        cmd = worked_example(
            make_state(cycle=1, current_item_version_id=11),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event=None,
        )
        self.assertEqual(cmd.goto, "practice")
        self.assertIsNone(cmd.update["current_item_version_id"])
        self.assertIsNone(cmd.update["submission"])

    def test_first_entry_persists_item_before_interrupt(self) -> None:
        cmd = worked_example(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event=None,
        )
        self.assertEqual(cmd.goto, "worked_example")
        self.assertEqual(cmd.update["current_item_version_id"], 11)


class ExampleGradeTest(unittest.TestCase):
    def test_grade_writes_example_result_only(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=1, score=1.0, detail="OK")

        cmd = example_grade(
            make_state(
                current_item_version_id=11,
                submission={"type": "submit", "answer": "36"},
            ),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            grader=grader,
        )
        self.assertEqual(cmd.goto, "example_solution")
        self.assertEqual(cmd.update["example_result"]["verdict"], 1)

    def test_grader_failure_becomes_needs_judge(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            raise RuntimeError("timeout")

        cmd = example_grade(
            make_state(
                current_item_version_id=11,
                submission={"type": "submit", "answer": "36"},
            ),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            grader=grader,
        )
        self.assertEqual(cmd.update["example_result"]["verdict"], 2)


class ExampleSolutionTest(unittest.TestCase):
    def test_solution_message_and_cleanup(self) -> None:
        cmd = example_solution(
            make_state(current_item_version_id=11, submission={"answer": "36"}),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
        )
        self.assertEqual(cmd.goto, "practice")
        message = cmd.update["messages"][0]
        self.assertIn("step one", message.content)
        self.assertIn("参考答案：36", message.content)
        self.assertIsNone(cmd.update["submission"])
        self.assertIsNone(cmd.update["example_result"])
        self.assertIsNone(cmd.update["current_item_version_id"])


if __name__ == "__main__":
    unittest.main()
