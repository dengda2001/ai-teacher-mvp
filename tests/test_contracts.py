"""T1 基础定义测试：类型/签名/计划校验；不测 graph 逻辑。"""
from __future__ import annotations

import unittest

from runtime.teaching import nodes
from runtime.teaching.contracts import Decision, Explanation, GradeResult, RunContext
from runtime.teaching.plan import LessonPlan, LessonStep, StepType, validate_plan
from runtime.teaching.state import TeachingState


class ContractsTest(unittest.TestCase):
    def test_state_fields(self):
        ann = TeachingState.__annotations__
        for key in (
            "tenant_id", "student_id", "chapter_id", "kp_id", "lesson_session_id",
            "current_item_version_id", "strategy", "cycle", "answer_attempt",
            "explain_segments", "explain_plan_key", "explain_index", "explain_done",
            "review_done", "review_timeout", "review_items", "review_index", "review_deadline_ms",
            "last_node", "pending_question", "last_verdict", "last_feedback", "hint_level",
            "submission", "example_result", "ends_at_ms",
            "assessment_mode", "threshold", "min_evidence", "chapter_complete", "kp_outcome",
            "context_pack", "memory_pack", "messages",
        ):
            self.assertIn(key, ann)

    def test_result_types(self):
        g = GradeResult(verdict=1, score=1.0, detail="ok")
        self.assertEqual(g.verdict, 1)
        e = Explanation(text="hello", strategy=2, source_refs=[{"anchor": "heat"}])
        self.assertEqual(e.text, "hello")
        d = Decision(next="summary", updates={"review_done": True})
        self.assertEqual(d.next, "summary")
        ctx = RunContext(
            trace_id="t1", thread_id="2:1:1", lesson_session_id=1,
            kp_id=1, step="explain", purpose="explain",
        )
        self.assertEqual(ctx.thread_id, "2:1:1")

    def test_plan_valid(self):
        step = LessonStep(StepType.EXPLAIN, "heat:s1", [10], strategy=0)
        plan = LessonPlan(kp_id=1, strategy=0, steps=[step])
        self.assertEqual(plan.to_dict()["kp_id"], 1)
        errors = validate_plan(
            plan, allowed_block_ids={10}, allowed_item_ids=set()
        )
        self.assertEqual(errors, [])

    def test_plan_rejects_unknown_block(self):
        step = LessonStep(StepType.EXPLAIN, "heat:s1", [999], strategy=0)
        plan = LessonPlan(kp_id=1, strategy=0, steps=[step])
        errors = validate_plan(plan, allowed_block_ids={10}, allowed_item_ids=set())
        self.assertTrue(any("block_id" in e for e in errors))

    def test_plan_rejects_unknown_item(self):
        step = LessonStep(StepType.CHECK, "heat:s1", [10], item_id=999, strategy=0)
        plan = LessonPlan(kp_id=1, strategy=0, steps=[step])
        errors = validate_plan(plan, allowed_block_ids={10}, allowed_item_ids={1})
        self.assertTrue(any("item_id" in e for e in errors))

    def test_plan_requires_check(self):
        step = LessonStep(StepType.EXPLAIN, "heat:s1", [10], strategy=0)
        plan = LessonPlan(kp_id=1, strategy=0, steps=[step])
        errors = validate_plan(
            plan, allowed_block_ids={10}, allowed_item_ids=set(), require_check=True
        )
        self.assertTrue(any("CHECK" in e for e in errors))

    def test_plan_rejects_duplicate_segment(self):
        s1 = LessonStep(StepType.EXPLAIN, "heat:s1", [10], strategy=0)
        s2 = LessonStep(StepType.CHECK, "heat:s1", [10], item_id=1, strategy=0)
        plan = LessonPlan(kp_id=1, strategy=0, steps=[s1, s2])
        errors = validate_plan(
            plan, allowed_block_ids={10}, allowed_item_ids={1}
        )
        self.assertTrue(any("duplicated" in e for e in errors))

    def test_node_signatures_exist(self):
        for name in (
            "begin", "prepare", "review_prev", "review", "review_grade",
            "explain_plan", "explain_kp", "worked_example", "example_grade", "example_solution",
            "practice", "grade", "student_turn", "followup_agent", "decide",
            "finish_kp", "next_kp", "summary", "time_check",
        ):
            self.assertTrue(callable(getattr(nodes, name)), name)

    def test_node_stubs_raise(self):
        with self.assertRaises(NotImplementedError):
            nodes.followup_agent({}, repos=None, ctx=None, teacher=None, event={})  # type: ignore[arg-type]
        with self.assertRaises(NotImplementedError):
            nodes.finish_kp({}, repos=None, ctx=None)  # type: ignore[arg-type]
        with self.assertRaises(NotImplementedError):
            nodes.summary({}, repos=None, ctx=None)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
