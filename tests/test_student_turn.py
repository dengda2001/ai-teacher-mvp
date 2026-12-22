"""student_turn 测试：共享闸门的 question/continue/retry 路由。"""
from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import patch

from runtime.teaching.contracts import RunContext
from runtime.teaching.events import EventType
from runtime.teaching.nodes import student_turn


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="student_turn",
        purpose="student_turn",
    )


def make_state(last_node: str = "grade", **overrides: Any) -> dict[str, Any]:
    state = {
        "last_node": last_node,
        "pending_question": None,
        "answer_attempt": 1,
        "hint_level": 0,
        "explain_index": 0,
        "explain_segments": [
            {"segment_id": "s1", "block_ids": [1]},
            {"segment_id": "s2", "block_ids": [2]},
        ],
    }
    state.update(overrides)
    return state


class StudentTurnTest(unittest.TestCase):
    def test_question_goes_to_followup(self) -> None:
        cmd = student_turn(
            make_state(),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.QUESTION, "text": "why?"},
        )
        self.assertEqual(cmd.goto, "followup_agent")
        self.assertEqual(cmd.update["pending_question"], "why?")

    def test_pending_question_skips_interrupt(self) -> None:
        cmd = student_turn(
            make_state(pending_question="why?"),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
        )
        self.assertEqual(cmd.goto, "followup_agent")

    def test_grade_continue_goes_to_decide(self) -> None:
        cmd = student_turn(
            make_state("grade"),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.CONTINUE},
        )
        self.assertEqual(cmd.goto, "decide")

    def test_explain_continue_advances_segment(self) -> None:
        cmd = student_turn(
            make_state("explain_kp"),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.CONTINUE},
        )
        self.assertEqual(cmd.goto, "explain_kp")
        self.assertEqual(cmd.update["explain_index"], 1)
        self.assertFalse(cmd.update["explain_done"])

    def test_explain_last_segment_goes_to_worked_example(self) -> None:
        cmd = student_turn(
            make_state("explain_kp", explain_index=1),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.CONTINUE},
        )
        self.assertEqual(cmd.goto, "worked_example")
        self.assertTrue(cmd.update["explain_done"])

    def test_explain_question_still_goes_to_followup_and_keeps_index(self) -> None:
        cmd = student_turn(
            make_state("explain_kp", explain_index=0),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.QUESTION, "text": "换种讲法再说一遍"},
        )
        self.assertEqual(cmd.goto, "followup_agent")
        self.assertEqual(cmd.update["pending_question"], "换种讲法再说一遍")
        self.assertNotIn("explain_index", cmd.update)

    def test_explain_skip_finishes_explain_and_goes_to_worked_example(self) -> None:
        cmd = student_turn(
            make_state(
                "explain_kp",
                explain_index=0,
                pending_question=None,
            ),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.SKIP},
        )
        self.assertEqual(cmd.goto, "worked_example")
        self.assertTrue(cmd.update["explain_done"])
        self.assertEqual(cmd.update["explain_index"], 2)
        self.assertIsNone(cmd.update["pending_question"])

    def test_skip_outside_explain_raises(self) -> None:
        for last_node in ("practice", "grade", "worked_example", "review", "review_feedback"):
            with self.subTest(last_node=last_node):
                with self.assertRaises(ValueError):
                    student_turn(
                        make_state(last_node),  # type: ignore[arg-type]
                        repos=None,  # type: ignore[arg-type]
                        ctx=make_ctx(),
                        event={"type": EventType.SKIP},
                    )

    def test_practice_does_not_allow_retry_before_submit(self) -> None:
        with self.assertRaises(ValueError):
            student_turn(
                make_state("practice"),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                event={"type": EventType.RETRY},
            )

    def test_grade_feedback_can_retry_once(self) -> None:
        cmd = student_turn(
            make_state("grade", answer_attempt=1),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.RETRY},
        )
        self.assertEqual(cmd.goto, "practice")
        self.assertEqual(cmd.update["answer_attempt"], 2)

    def test_retry_blocked_after_max_attempts(self) -> None:
        with self.assertRaises(ValueError):
            student_turn(
                make_state("grade", answer_attempt=2),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                event={"type": EventType.RETRY},
            )

    def test_retry_outside_practice_or_grade_raises(self) -> None:
        with self.assertRaises(ValueError):
            student_turn(
                make_state("explain_kp"),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                event={"type": EventType.RETRY},
            )

    def test_review_continue_goes_back_to_review(self) -> None:
        cmd = student_turn(
            make_state("review"),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.CONTINUE},
        )
        self.assertEqual(cmd.goto, "review")

    def test_review_feedback_payload_only_continue_and_question(self) -> None:
        state = make_state(
            "review_feedback",
            review_items=[11, 12],
            review_index=1,
            review_done=False,
            review_result={"item_version_id": 11},
            last_submission={"type": "submit"},
        )
        with patch(
            "runtime.teaching.nodes.interrupt",
            return_value={"type": EventType.CONTINUE},
        ) as fake_interrupt:
            cmd = student_turn(
                state,  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
            )
        payload = fake_interrupt.call_args.args[0]
        self.assertEqual(
            payload,
            {
                "type": "student_turn",
                "last_node": "review_feedback",
                "options": ["continue", "question"],
            },
        )
        self.assertEqual(cmd.goto, "review")
        self.assertNotIn("review_index", cmd.update)

    def test_review_feedback_continue_goes_to_next_review_question(self) -> None:
        cmd = student_turn(
            make_state(
                "review_feedback",
                review_items=[11, 12],
                review_index=1,
                review_done=False,
                review_result={"item_version_id": 11},
                last_submission={"type": "submit"},
            ),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.CONTINUE},
        )
        self.assertEqual(cmd.goto, "review")
        self.assertNotIn("review_index", cmd.update)
        self.assertIsNone(cmd.update["review_result"])
        self.assertIsNone(cmd.update["last_submission"])
        self.assertIsNone(cmd.update["current_item_version_id"])

    def test_review_feedback_continue_after_last_goes_to_review_end(self) -> None:
        cmd = student_turn(
            make_state(
                "review_feedback",
                review_items=[11, 12],
                review_index=2,
                review_done=True,
                review_result={"item_version_id": 12, "has_more": False},
                current_item_version_id=12,
            ),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.CONTINUE},
        )
        self.assertEqual(cmd.goto, "review_end")
        self.assertTrue(cmd.update["review_done"])
        self.assertIsNone(cmd.update["review_result"])
        self.assertIsNone(cmd.update["current_item_version_id"])

    def test_review_feedback_question_goes_to_followup(self) -> None:
        cmd = student_turn(
            make_state(
                "review_feedback",
                review_items=[11, 12],
                review_index=1,
                review_done=False,
            ),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.QUESTION, "text": "why?"},
        )
        self.assertEqual(cmd.goto, "followup_agent")
        self.assertEqual(cmd.update["pending_question"], "why?")

    def test_review_feedback_rejects_retry(self) -> None:
        with self.assertRaises(ValueError):
            student_turn(
                make_state(
                    "review_feedback",
                    review_items=[11, 12],
                    review_index=1,
                    review_done=False,
                ),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                event={"type": EventType.RETRY},
            )

    def test_unknown_last_node_goes_to_summary(self) -> None:
        cmd = student_turn(
            make_state("wat"),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            event={"type": EventType.CONTINUE},
        )
        self.assertEqual(cmd.goto, "summary")

    def test_unknown_event_raises(self) -> None:
        with self.assertRaises(ValueError):
            student_turn(
                make_state(),  # type: ignore[arg-type]
                repos=None,  # type: ignore[arg-type]
                ctx=make_ctx(),
                event={"type": "wat"},
            )


if __name__ == "__main__":
    unittest.main()
