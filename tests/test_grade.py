"""grade 节点测试：判分、answer 写入、kp_progress 投影。"""
from __future__ import annotations

import unittest
from typing import Any

from domain.enums import AnswerSource, Verdict
from domain.repositories import Repos
from runtime.teaching.contracts import GradeResult, RunContext
from runtime.teaching.nodes import grade


class FakeItemRepo:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def by_version_id(self, item_version_id: int) -> dict[str, Any] | None:
        self.calls.append(item_version_id)
        return {
            "item_version_id": item_version_id,
            "item_id": 7,
            "stem": "What is P?",
            "answer_type": 0,
        }


class FakeAnswerRepo:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def insert(self, **fields: Any) -> int:
        # 模拟 UNIQUE(submission_id)：重复插入直接忽略
        if any(row["submission_id"] == fields["submission_id"] for row in self.rows):
            return 0
        self.rows.append(fields)
        return len(self.rows)

    def list_for_kp(self, student_id: int, kp_id: int) -> list[dict[str, Any]]:
        return self.rows

    def first_attempts(
        self, student_id: int, kp_id: int, cycle: int
    ) -> list[dict[str, Any]]:
        return [
            row
            for row in self.rows
            if row["attempt_no"] == 1 and row["cycle"] == cycle
        ]


class FakeProgressRepo:
    def __init__(self) -> None:
        self.upserts: list[dict[str, Any]] = []

    def upsert(self, student_id: int, kp_id: int, **fields: Any) -> None:
        self.upserts.append({"student_id": student_id, "kp_id": kp_id, **fields})


def make_repos(
    items: FakeItemRepo, answers: FakeAnswerRepo, progress: FakeProgressRepo
) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=progress,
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
        step="grade",
        purpose="grade",
    )


def make_state(**overrides: Any) -> dict[str, Any]:
    state = {
        "tenant_id": 1,
        "student_id": 2,
        "lesson_session_id": 10,
        "kp_id": 1,
        "current_item_version_id": 11,
        "cycle": 0,
        "answer_attempt": 1,
        "strategy": 0,
        "submission": {"answer": {"P": "36"}, "think_s": 12.5},
    }
    state.update(overrides)
    return state


class GradeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.items = FakeItemRepo()
        self.answers = FakeAnswerRepo()
        self.progress = FakeProgressRepo()
        self.repos = make_repos(self.items, self.answers, self.progress)

    def test_retired_item_in_resumed_checkpoint_has_no_new_evidence(self) -> None:
        self.items.by_version_id = lambda item_id: {"item_version_id": item_id, "item_status": 1}
        calls = []
        out = grade(make_state(), repos=self.repos, ctx=make_ctx(),
                    grader=lambda *args, **kwargs: calls.append(args), event={}, now_ms=1000)
        self.assertEqual(calls, [])
        self.assertEqual(out["last_verdict"]["verdict"], Verdict.NEEDS_JUDGE)
        self.assertEqual(self.progress.upserts[-1]["evidence_n"], 0)

    def test_correct_first_attempt_updates_projection(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.CORRECT, score=1.0, detail="OK")

        out = grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={"type": "submit"},
            now_ms=1000,
        )

        self.assertEqual(len(self.answers.rows), 1)
        row = self.answers.rows[0]
        self.assertEqual(row["source"], AnswerSource.PRACTICE)
        self.assertEqual(row["verdict"], Verdict.CORRECT)
        self.assertEqual(row["attempt_no"], 1)
        self.assertEqual(
            self.progress.upserts[-1]["correct_n"], 1
        )
        self.assertEqual(self.progress.upserts[-1]["wrong_n"], 0)
        self.assertEqual(self.progress.upserts[-1]["evidence_n"], 1)
        self.assertGreater(self.progress.upserts[-1]["level"], 0.6)
        self.assertEqual(out["last_verdict"]["verdict"], Verdict.CORRECT)
        self.assertEqual(out["last_node"], "grade")
        self.assertIsNone(out["submission"])

    def test_support_is_separate_from_grading(self) -> None:
        for state, expected in [
            ({}, "independent"),
            ({"asked_item_id": 11}, "question"),
            ({"hint_level": 1, "asked_item_id": 11}, "hint"),
            ({"answer_attempt": 2, "hint_level": 1}, "repeat"),
            ({"cycle": 1}, "repeat"),
        ]:
            with self.subTest(state=state):
                self.answers.rows.clear()
                out = grade(
                    make_state(**state), repos=self.repos, ctx=make_ctx(),
                    grader=lambda *_: GradeResult(verdict=Verdict.CORRECT, score=1.0),
                    event={"type": "submit"}, now_ms=1000,
                )
                self.assertEqual(out["last_verdict"]["support"], expected)
                self.assertEqual(self.answers.rows[0]["verdict"], Verdict.CORRECT)

    def test_prior_review_prevents_first_independent_label(self) -> None:
        self.answers.insert(
            submission_id="review", item_version_id=11, source=AnswerSource.DIAGNOSTIC,
            attempt_no=1, cycle=2,
        )
        out = grade(
            make_state(), repos=self.repos, ctx=make_ctx(),
            grader=lambda *_: GradeResult(verdict=Verdict.CORRECT, score=1.0),
            event={"type": "submit"}, now_ms=1000,
        )
        self.assertEqual(out["last_verdict"]["support"], "repeat")

    def test_partial_counts_as_wrong(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.PARTIAL, score=0.5)

        grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )
        self.assertEqual(self.progress.upserts[-1]["wrong_n"], 1)
        self.assertEqual(self.progress.upserts[-1]["evidence_n"], 1)

    def test_needs_judge_does_not_count_evidence(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.NEEDS_JUDGE, score=None)

        grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )
        self.assertEqual(self.progress.upserts[-1]["evidence_n"], 0)
        self.assertEqual(self.progress.upserts[-1]["level"], 0.0)

    def test_grader_exception_becomes_needs_judge(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            raise RuntimeError("judge timeout")

        out = grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )
        self.assertEqual(out["last_verdict"]["verdict"], Verdict.NEEDS_JUDGE)
        self.assertEqual(self.answers.rows[0]["verdict"], Verdict.NEEDS_JUDGE)

    def test_duplicate_submission_is_idempotent(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.CORRECT, score=1.0)

        kwargs = dict(
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )
        grade(make_state(), **kwargs)  # type: ignore[arg-type]
        grade(make_state(), **kwargs)  # type: ignore[arg-type]
        self.assertEqual(len(self.answers.rows), 1)
        self.assertEqual(self.progress.upserts[-1]["correct_n"], 1)

    def test_answer_is_serialized_as_json(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            self.assertEqual(submitted, '{"P": "36"}')
            return GradeResult(verdict=Verdict.CORRECT, score=1.0)

        grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )


if __name__ == "__main__":
    unittest.main()
