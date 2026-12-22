import json
import unittest
from unittest.mock import Mock

from api.dev_components import DevGrader
from domain.enums import Verdict
from llm.grader import LLMGrader
from llm.types import LLMError


class MultipartGradeTests(unittest.TestCase):
    def setUp(self):
        self.parts = [
            {"id": "cost", "label": "成本", "marks": 3, "input": {
                "kind": "numeric", "fields": [{"key": "x", "label": "金额", "value": 2, "tolerance": 0.1}]}},
            {"id": "pick", "label": "选择", "marks": 2, "input": {
                "kind": "choice", "multiple": True, "correct": ["a", "c"],
                "options": [{"id": k, "label": k.upper()} for k in "abc"]}},
            *[{"id": key, "label": key, "marks": 1, "input": {
                "kind": "short_text", "rubric": "说明影响", "distinct_group": group}}
              for key, group in (("alpha", "effects"), ("beta", "effects"), ("gamma", "other"))],
        ]
        self.item = {"answer_type": 4, "stem": "说明影响",
                     "answer_spec": {"type": "multi_part", "parts": self.parts}}
        self.answers = {"cost": {"kind": "numeric", "values": {"x": "2.05"}},
                        "pick": {"kind": "choice", "selected": ["c", "a"]}}
        self.gateway = Mock()
        self.grader = LLMGrader(self.gateway)

    def test_weighted_missing_and_exact_choice(self):
        self.item["answer_spec"] = json.dumps(self.item["answer_spec"])
        for grader in (DevGrader(), self.grader):
            result = grader(self.item, json.dumps(self.answers))
            self.assertEqual((result.verdict, result.score), (Verdict.PARTIAL, 5/8))
            self.assertIn("成本（3/3）", result.detail)
            self.assertEqual(result.detail.count("未作答"), 3)
        for selected in (["a"], ["a", "c", "c"], ["a", "b", "c"]):
            self.answers["pick"]["selected"] = selected
            self.assertEqual(self.grader(self.item, json.dumps(self.answers)).score, 3/8)
        self.assertEqual(self.grader(self.item, "{}").score, 0)
        self.gateway.complete_json.assert_not_called()

    def test_batch_and_distinct_groups(self):
        for key in ("alpha", "beta", "gamma"):
            self.answers[key] = {"kind": "short_text", "text": "上涨。" if key == "beta" else "上涨"}
        self.gateway.complete_json.return_value = ({
            "alpha": {"verdict": "correct", "detail": "完整"},
            "gamma": {"verdict": "partial", "detail": "缺少解释"},
        }, None)
        result = self.grader(self.item, json.dumps(self.answers), trace_id="t")
        self.assertEqual(result.score, 6.5/8)
        self.assertIn("beta（0/1）回答重复", result.detail)
        self.gateway.complete_json.assert_called_once()
        request = self.gateway.complete_json.call_args.args[0]
        self.assertEqual(request.metadata["trace_id"], "t")
        written = json.loads(request.messages[-1]["content"])["written"]
        self.assertEqual([p["key"] for p in written], ["alpha", "gamma"])

    def test_missing_or_failed_judgment(self):
        self.answers["beta"] = {"kind": "short_text", "text": "回答"}
        self.gateway.complete_json.side_effect = [({}, None), LLMError("offline")]
        for grader in (DevGrader(), self.grader, self.grader):
            result = grader(self.item, json.dumps(self.answers))
            self.assertEqual(result.verdict, Verdict.NEEDS_JUDGE)
            self.assertIsNone(result.score)
            self.assertIn("选择（2/2）", result.detail)
            self.assertIn("beta（待复核）", result.detail)
