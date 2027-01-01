"""Source, drawing, timing, generation and manual review boundaries."""
import copy
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from app import openmaic_visual_plan as plan
from tests.test_openmaic_guided_spec import _course


def drawing():
    return {
        "schema": plan.SCHEMA, "kp_id": "angle", "source_refs": ["#fig"],
        "mode": "interaction", "reason": "点选后再揭示角度",
        "objects": [
            dict(id="a", type="arc", role="given", cx=300, cy=300, r=150, start=0, end=90),
            dict(id="b", type="text", role="answer", x=450, y=220, text="90°"),
        ],
        "steps": [
            dict(speech_index=0, phase="predict", actions=[
                dict(type="draw", target="a"), dict(type="interact", target="a")]),
            dict(speech_index=1, phase="reveal", actions=[
                dict(type="show", target="b"), dict(type="erase", target="a")]),
        ],
    }


def response(spec):
    reply = Mock(status_code=200)
    reply.json.return_value = {
        "model": plan.guided.MODEL, "usage": {"prompt_tokens": 500, "completion_tokens": 300},
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(spec)}}],
    }
    return reply


@patch.dict(os.environ, LLM_BASE_URL="https://example.invalid", LLM_API_KEY="fake", LLM_MODEL=plan.guided.MODEL)
class VisualPlanTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.context = dict(kp={"target": "angle", "title": "角"}, language="zh",
                            source_quotes=[dict(selector="#fig", text="直角为90°")],
                            teacher_script=[dict(text="这个角多大？"), dict(text="这是一个直角。")])

    def test_two_subjects_cache_and_language(self):
        physics = plan.build_context(_course(), "heat", "en")
        spec = drawing()
        spec.update(kp_id="heat", source_refs=["#cue1"], reason="Reveal the power relation", mode="formula")
        spec["objects"] = [dict(id="p", type="formula", role="given", x=120, y=200, text="P = VI")]
        for i, step in enumerate(spec["steps"]):
            step.update(phase="explain", actions=[dict(type="highlight" if i else "show", target="p")])
        for context, candidate in [(physics, spec), (self.context, drawing())]:
            post = Mock(return_value=response(candidate))
            original = copy.deepcopy(context)
            result = plan.generate_context(context, self.out, post=post)
            self.assertEqual(result["spec"], candidate)
            self.assertEqual(result["review_status"], "pending")
            self.assertTrue(plan.generate_context(context, self.out, post=post)["cached"])
            self.assertEqual(post.call_count, 1)
            for change in (dict(language="zh" if context["language"] == "en" else "en"), dict(source_sha="new"),
                           dict(teacher_script=[dict(text="Question?"), dict(text="Explanation")])):
                plan.generate_context(context | change, self.out, post=post)
            self.assertEqual(post.call_count, 4)
            self.assertEqual(context, original)

    def test_structure_and_disclosure(self):
        for key, value in (("schema", "old"), ("source_refs", []), ("source_refs", ["#invented"]),
                           ("steps", []), ("mode", "script"), ("html", "x")):
            self.assertTrue(plan.validate_candidate(drawing() | {key: value}, self.context))
        for index, change in [(0, dict(r=True)), (0, dict(cx=float("nan"))), (0, dict(cy=510)),
                              (0, dict(type="path")), (0, dict(start=90)), (0, dict(role="answer")),
                              (1, dict(text="<img>")), (1, dict(id="a")), (1, dict(x=-1))]:
            spec = drawing()
            spec["objects"][index].update(change)
            self.assertTrue(plan.validate_candidate(spec, self.context), change)
        for change in [dict(type="javascript"), dict(target="unknown"), dict(type="erase")]:
            spec = drawing()
            spec["steps"][0]["actions"][0].update(change)
            self.assertTrue(plan.validate_candidate(spec, self.context))
        for change in [dict(speech_index=0), dict(phase="explain")]:
            spec = drawing()
            spec["steps"][1].update(change)
            self.assertTrue(plan.validate_candidate(spec, self.context))

    def test_failed_generation_no_candidate_or_speech(self):
        post = Mock(return_value=response(drawing() | {"source_refs": []}))
        result = plan.generate_context(self.context, self.out, post=post)
        self.assertEqual(result["fallback"], "retain_original")
        self.assertEqual(result["errors"], ["source_refs"])
        self.assertNotIn("spec", result)
        post.reset_mock()
        with patch.object(plan.guided, "LIMIT", 0):
            result = plan.generate_context(self.context, self.out, post=post)
            self.assertEqual(result["errors"], ["budget_exceeded"])
        post.assert_not_called()
        self.assertEqual(plan.generate_context({}, self.out, post=post)["status"], "fallback")

    def test_review_bound_to_input(self):
        db = self.out / "review.sqlite"
        store = plan.VisualPlanStore(db, self.context)
        revision = store.submit(store.key, drawing())
        self.assertIsNone(store.latest_approved(store.key))
        other = plan.VisualPlanStore(db, self.context | {"language": "en"})
        with self.assertRaisesRegex(ValueError, "context_mismatch"):
            other.approve(revision, "teacher")
        store.approve(revision, "teacher")
        self.assertEqual(store.latest_approved(store.key)["spec"], drawing())
        self.assertIsNone(other.latest_approved(other.key))
