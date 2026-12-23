"""practice 节点测试：选题幂等、submit/question/hint 分流。"""
from __future__ import annotations

import unittest
from typing import Any

from domain.enums import AnswerSource, ItemPurpose, Verdict
from domain.repositories import Repos
from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import _fields_from_spec, practice


class FakeItemRepo:
    def __init__(self, items: dict[int, dict[str, Any]]) -> None:
        self.items = items
        self.by_version_calls: list[int] = []

    def approved_for_kp(
        self, kp_id: int, purpose: ItemPurpose | None = None
    ) -> list[dict[str, Any]]:
        return list(self.items.values())

    def by_version_id(self, item_version_id: int) -> dict[str, Any] | None:
        self.by_version_calls.append(item_version_id)
        return self.items.get(item_version_id)


class FakeAnswerRepo:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []

    def list_for_kp(
        self, student_id: int, kp_id: int, cycle: int | None = None
    ) -> list[dict[str, Any]]:
        return self.rows


def make_repos(items: FakeItemRepo, answers: FakeAnswerRepo | None = None) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=None,
        items=items,
        content=None,
        answers=answers or FakeAnswerRepo(),
        memory=None,
        events=None,
    )


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="practice",
        purpose="practice",
    )


def make_state(**overrides: Any) -> dict[str, Any]:
    state = {
        "student_id": 2,
        "kp_id": 1,
        "cycle": 0,
        "current_item_version_id": None,
        "answer_attempt": 1,
        "hint_level": 0,
        "submission": None,
        "context_pack": {
            "practice_items": [
                {"item_version_id": 11, "stem": "Q1"},
                {"item_version_id": 12, "stem": "Q2"},
            ]
        },
    }
    state.update(overrides)
    return state


def make_items() -> FakeItemRepo:
    return FakeItemRepo(
        {
            11: {
                "item_version_id": 11,
                "item_id": 1,
                "stem": "Q1",
                "answer_type": 0,
                "answer_spec": {"fields": [{"key": "P"}]},
            },
            12: {
                "item_version_id": 12,
                "item_id": 2,
                "stem": "Q2",
                "answer_type": 3,
                "answer_spec": {},
            },
        }
    )


class PracticeTest(unittest.TestCase):
    def test_submit_routes_to_grade(self) -> None:
        cmd = practice(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event={"type": "submit", "answer": {"P": "36"}},
        )
        self.assertEqual(cmd.goto, "grade")
        self.assertEqual(cmd.update["current_item_version_id"], 11)
        self.assertEqual(cmd.update["submission"]["type"], "submit")

    def test_question_routes_to_student_turn(self) -> None:
        cmd = practice(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event={"type": "question", "text": "why?"},
        )
        self.assertEqual(cmd.goto, "student_turn")
        self.assertEqual(cmd.update["last_node"], "practice")
        self.assertEqual(cmd.update["pending_question"], "why?")

    def test_hint_does_not_submit_and_returns_text(self) -> None:
        cmd = practice(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event={"type": "hint"},
        )
        self.assertEqual(cmd.goto, "practice")
        self.assertEqual(cmd.update["hint_level"], 1)
        self.assertIsNone(cmd.update["submission"])
        self.assertTrue(str(cmd.update.get("hint_text") or "").strip())

    def test_reuses_current_item_on_reentry(self) -> None:
        cmd = practice(
            make_state(current_item_version_id=12),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event={"type": "submit", "answer": "x"},
        )
        self.assertEqual(cmd.update["current_item_version_id"], 12)
        self.assertEqual(cmd.update["answer_attempt"], 1)

    def test_skips_already_answered_item_when_selecting_new(self) -> None:
        answers = FakeAnswerRepo(
            [
                {
                    "item_version_id": 11,
                    "source": AnswerSource.PRACTICE,
                }
            ]
        )
        cmd = practice(
            make_state(current_item_version_id=None),  # type: ignore[arg-type]
            repos=make_repos(make_items(), answers),
            ctx=make_ctx(),
            event={"type": "submit", "answer": "x"},
        )
        self.assertEqual(cmd.update["current_item_version_id"], 12)

    def test_replan_cycle_prefers_item_never_answered_before(self) -> None:
        answers = FakeAnswerRepo(
            [
                {
                    "item_version_id": 11,
                    "source": AnswerSource.PRACTICE,
                    "cycle": 0,
                }
            ]
        )
        cmd = practice(
            make_state(cycle=1, current_item_version_id=None),  # type: ignore[arg-type]
            repos=make_repos(make_items(), answers),
            ctx=make_ctx(),
            event={"type": "submit", "answer": "x"},
        )
        self.assertEqual(cmd.update["current_item_version_id"], 12)

    def test_pending_question_is_offered_again_when_all_other_items_consumed(self) -> None:
        answers = FakeAnswerRepo(
            [
                {
                    "item_version_id": 11,
                    "source": AnswerSource.PRACTICE,
                    "cycle": 0,
                    "attempt_no": 1,
                    "verdict": Verdict.CORRECT,
                },
                {
                    "item_version_id": 12,
                    "source": AnswerSource.PRACTICE,
                    "cycle": 0,
                    "attempt_no": 1,
                    "verdict": Verdict.NEEDS_JUDGE,
                },
            ]
        )
        cmd = practice(
            make_state(current_item_version_id=None),  # type: ignore[arg-type]
            repos=make_repos(make_items(), answers),
            ctx=make_ctx(),
            event={"type": "submit", "answer": "x"},
        )
        self.assertEqual(cmd.update["current_item_version_id"], 12)

    def test_unseen_item_still_preferred_over_pending_item(self) -> None:
        answers = FakeAnswerRepo(
            [
                {
                    "item_version_id": 11,
                    "source": AnswerSource.PRACTICE,
                    "cycle": 0,
                    "attempt_no": 1,
                    "verdict": Verdict.NEEDS_JUDGE,
                }
            ]
        )
        cmd = practice(
            make_state(current_item_version_id=None),  # type: ignore[arg-type]
            repos=make_repos(make_items(), answers),
            ctx=make_ctx(),
            event={"type": "submit", "answer": "x"},
        )
        self.assertEqual(cmd.update["current_item_version_id"], 12)

    def test_explanation_only_without_items_goes_to_finish_kp(self) -> None:
        cmd = practice(
            make_state(
                context_pack={"practice_items": []},
                assessment_mode=1,
            ),  # type: ignore[arg-type]
            repos=make_repos(FakeItemRepo({})),
            ctx=make_ctx(),
        )
        self.assertEqual(cmd.goto, "finish_kp")
        self.assertEqual(cmd.update["kp_outcome"], 2)

    def test_non_explanation_only_without_items_goes_to_summary(self) -> None:
        cmd = practice(
            make_state(context_pack={"practice_items": []}, assessment_mode=0),  # type: ignore[arg-type]
            repos=make_repos(FakeItemRepo({})),
            ctx=make_ctx(),
        )
        self.assertEqual(cmd.goto, "summary")

    def test_unknown_event_raises(self) -> None:
        with self.assertRaises(ValueError):
            practice(
                make_state(),  # type: ignore[arg-type]
                repos=make_repos(make_items()),
                ctx=make_ctx(),
                event={"type": "wat"},
            )


    def test_first_entry_persists_item_before_interrupt(self) -> None:
        cmd = practice(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(make_items()),
            ctx=make_ctx(),
            event=None,
        )
        self.assertEqual(cmd.goto, "practice")
        self.assertEqual(cmd.update["current_item_version_id"], 11)


class FieldLeakTest(unittest.TestCase):
    def test_fields_whitelist_drops_answer_values(self) -> None:
        fields = _fields_from_spec(
            {
                "fields": [
                    {
                        "key": "R",
                        "label": "Resistance",
                        "unit": "Ω",
                        "kind": "numeric",
                        "value": 4.0,
                        "tolerance": 0.05,
                    }
                ]
            }
        )
        self.assertEqual(
            fields,
            [{"key": "R", "label": "Resistance", "unit": "Ω", "kind": "numeric"}],
        )


if __name__ == "__main__":
    unittest.main()
