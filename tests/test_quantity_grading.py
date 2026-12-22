"""Exercise the same seeded questions with both classroom graders."""
import json
import unittest

from api.dev_components import DevGrader
from app.seed import PRACTICE_SPECS
from domain.enums import Verdict
from llm.grader import LLMGrader


class GraderParity(unittest.TestCase):
    def test_fault_current(self):
        item = {"answer_type": 0, "answer_spec": PRACTICE_SPECS["earth", 13][2]}
        for teacher in (LLMGrader(None), DevGrader()):
            for value, verdict in (
                ("25*2", Verdict.PARTIAL), ("0.05 kA", Verdict.PARTIAL),
                ("I = 230/4.6 = 50 A", Verdict.PARTIAL), ("50 mA", Verdict.INCORRECT),
                ("50/2", Verdict.INCORRECT), ("5,0", Verdict.INCORRECT),
                ("50 W", Verdict.NEEDS_JUDGE), ("50 +", Verdict.NEEDS_JUDGE),
            ):
                with self.subTest(teacher=type(teacher).__name__, value=value):
                    result = teacher(item, json.dumps({"I_fault": value}))
                    self.assertEqual(result.verdict, verdict)
                    if verdict == Verdict.PARTIAL:
                        self.assertEqual(result.score, 0.5)
                        self.assertIn("计算（1/1）", result.detail)
                        self.assertIn("未作答", result.detail)

    def test_expression_not_first_number(self):
        for teacher in (LLMGrader(None), DevGrader()):
            for expected, verdict in ((12, Verdict.CORRECT), (2, Verdict.INCORRECT)):
                item = {"answer_type": 0, "answer_spec": {"fields": [
                    {"key": "x", "value": expected}
                ]}}
                self.assertEqual(teacher(item, "2*3*2").verdict, verdict)
