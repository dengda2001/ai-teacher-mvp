import json
import unittest
from unittest.mock import Mock

from domain.enums import Verdict
from llm.grader import LLMGrader
from llm.numeric_grade import grade_numeric
from llm.types import LLMError


class MixedGradeTests(unittest.TestCase):
    def setUp(self):
        self.item = {"answer_type": 0, "stem": "计算并说明两个原因", "answer_spec": json.dumps({
            "fields": [{"key": "a", "value": 1}, {"key": "b", "value": 2}],
            "written": [{"key": f"reason{i}", "label": f"原因{i}", "rubric": "说明原因",
                         "distinct_group": "causes"}
                        for i in (1, 2)],
        })}
        self.gateway = Mock()
        self.grader = LLMGrader(self.gateway)
        self.answers = dict(a=1, b=2, reason1="价格上涨", reason2="成本增加")
        self.results = {key: {"verdict": "correct", "detail": "符合要求"}
                        for key in ("reason1", "reason2")}
        self.gateway.complete_json.return_value = (self.results, None)

    def test_numbers_only(self):
        result = self.grader(self.item, '{"a":1,"b":2}')
        self.assertEqual((result.verdict, result.score), (Verdict.PARTIAL, 1/3))
        self.assertEqual(result.detail.count("未作答"), 2)
        self.gateway.complete_json.assert_not_called()

    def test_missing_or_duplicate_reason(self):
        for answer in ("", "价格 上涨。"):
            result = self.grader(self.item, json.dumps(dict(self.answers, reason2=answer)))
            self.assertEqual(result.score, 2/3)
            self.assertIn("原因2（0/1）", result.detail)

    def test_one_call_and_equal_weight(self):
        result = self.grader(self.item, json.dumps(self.answers), trace_id="t")
        self.assertEqual(result.verdict, Verdict.CORRECT)
        self.gateway.complete_json.assert_called_once()
        self.assertEqual(self.gateway.complete_json.call_args.args[0].metadata["trace_id"], "t")
        self.answers["a"] = 0
        self.results["reason2"] = {"verdict": "incorrect", "detail": "同义重复"}
        result = self.grader(self.item, json.dumps(self.answers))
        self.assertEqual(result.score, 0.5)
        self.assertIn("同义重复", result.detail)

    def test_review_on_missing_evidence(self):
        submission = json.dumps(self.answers)
        del self.results["reason2"]
        incomplete = self.grader(self.item, submission)
        self.gateway.complete_json.side_effect = LLMError("offline")
        failed = self.grader(self.item, submission)
        for result in (incomplete, failed, grade_numeric(self.item, submission)):
            self.assertEqual(result.verdict, Verdict.NEEDS_JUDGE)
            self.assertIsNone(result.score)
            self.assertIn("计算（1/1）", result.detail)
            self.assertIn("解释待复核", result.detail)
