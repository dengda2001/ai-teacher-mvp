import copy
import json
import unittest
from unittest.mock import Mock

from api.dev_components import DevGrader
from api.errors import ApiError
from api.multipart import validate_parts
from app.bank_draft import propose
from domain.enums import Verdict
from domain.multipart import parse_spec, public_spec

CHEMISTRY = {
    "type": "multi_part",
    "parts": [
        {"id": "amount", "label": "物质的量", "marks": 2, "input": {
            "kind": "numeric", "fields": [{"key": "n", "label": "n", "value": 2, "unit": "mol"}]}},
        {"id": "family", "label": "哪些是醇", "marks": 1, "input": {
            "kind": "choice", "multiple": True, "correct": ["a", "b"],
            "options": [{"id": "a", "label": "甲醇"}, {"id": "b", "label": "乙醇"},
                        {"id": "c", "label": "甲烷"}]}},
    ],
}


class MultipartContractTests(unittest.TestCase):
    def test_chemistry(self):
        public = public_spec(json.dumps(CHEMISTRY))
        self.assertNotIn("correct", json.dumps(public))
        answers = {"amount": {"kind": "numeric", "values": {"n": "4/2 mol"}},
                   "family": {"kind": "choice", "selected": ["b", "a"]}}
        self.assertEqual(validate_parts(public, answers), answers)
        grader = DevGrader()
        item = {"answer_type": 4, "answer_spec": CHEMISTRY}
        self.assertEqual(grader(item, json.dumps(answers)).verdict, Verdict.CORRECT)
        for selected in (["a", "a"], ["x"], [], [[]]):
            answers["family"]["selected"] = selected
            with self.assertRaises(ApiError):
                validate_parts(public, answers)

    def test_malformed(self):
        for key, value in (("marks", 0), ("marks", True), ("marks", float("nan")),
                           ("id", "family"), ("input", {"kind": "drawing"}),
                           ("input", {"kind": "short_text", "rubric": ""})):
            spec = copy.deepcopy(CHEMISTRY)
            spec["parts"][0][key] = value
            with self.assertRaises(ValueError):
                parse_spec(spec)
        for key in ("value", "tolerance"):
            spec = copy.deepcopy(CHEMISTRY)
            spec["parts"][0]["input"]["fields"][0][key] = float("inf")
            with self.assertRaises(ValueError):
                parse_spec(spec)

    def test_english_draft_keeps_quotes_and_never_publishes(self):
        source = dict(subject="English", chapter_id="poetry", id="simile", sha256="digest",
                      locator="section-3", stem="Name the comparison. Explain the effect.",
                      answer="A simile. It suggests speed.")
        model = Mock()
        result = {"type": "multi_part", "parts": [
            dict(id="a", label="Name the comparison.", marks=1, prompt_quote="Name the comparison.",
                 answer_quote="A simile.", input=dict(kind="short_text", rubric="Identifies simile")),
            dict(id="b", label="Explain the effect.", marks=2, prompt_quote="Explain the effect.",
                 answer_quote="It suggests speed.", input=dict(kind="short_text", rubric="Conveys speed")),
        ]}
        model.complete_json.return_value = (result, None)
        draft = propose(source, model)
        self.assertEqual(draft["status"], "pending")
        self.assertEqual(draft["source"]["sha256"], "digest")
        self.assertEqual(draft["evidence"]["a"]["answer_quote"], "A simile.")
        self.assertNotIn("simile", json.dumps(public_spec(draft["answer_spec"])))
        result["parts"][1]["answer_quote"] = "Invented"
        self.assertNotIn("answer_spec", propose(source, model))
        self.assertNotIn("answer_spec", propose(dict(source, media='["image"]'), model))
        self.assertEqual(model.complete_json.call_count, 2)
