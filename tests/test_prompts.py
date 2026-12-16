"""Prompt 加载测试：科目 teacher + strategy + review recap 组合。"""
from __future__ import annotations

import unittest

from runtime.teaching.prompts import (
    compose_explain_prompt,
    load_explain_prompts,
    load_plan_prompts,
)


class PromptTest(unittest.TestCase):
    def test_physics_and_worked_example(self) -> None:
        prompts = load_explain_prompts("physics", 1)
        self.assertIn("Physics", prompts["teacher"])
        self.assertIn("例题", prompts["strategy"])
        self.assertIn("不提前", prompts["system"])

    def test_unknown_subject_falls_back_to_generic(self) -> None:
        prompts = load_explain_prompts("astrology", 0)
        self.assertIn("Leaving Cert", prompts["teacher"])

    def test_unknown_strategy_falls_back_to_default(self) -> None:
        prompts = load_explain_prompts("physics", 99)
        self.assertIn("标准讲法", prompts["strategy"])

    def test_review_timeout_includes_recap(self) -> None:
        prompts = load_explain_prompts("physics", 4, review_timeout=True)
        self.assertIn("复习时间已到", prompts["recap"])
        self.assertIn("编号步骤", prompts["strategy"])

    def test_compose_order(self) -> None:
        text = compose_explain_prompt("physics", 1, review_timeout=True)
        system_pos = text.index("不提前")
        teacher_pos = text.index("Physics")
        recap_pos = text.index("复习时间已到")
        self.assertLess(system_pos, teacher_pos)
        self.assertLess(teacher_pos, recap_pos)

    def test_unsafe_subject_falls_back_to_generic(self) -> None:
        prompts = load_explain_prompts("../../README", 0)
        self.assertIn("Leaving Cert", prompts["teacher"])

    def test_plan_prompt_requires_all_blocks(self) -> None:
        prompt = load_plan_prompts("physics")["plan"]
        self.assertIn("覆盖", prompt)
        self.assertIn("1–4", prompt)

    def test_plan_prompt_has_segment_schema(self) -> None:
        prompts = load_plan_prompts("physics")
        self.assertIn("Physics", prompts["teacher"])
        self.assertIn("segments", prompts["plan"])
        self.assertIn("block_ids", prompts["plan"])


if __name__ == "__main__":
    unittest.main()
