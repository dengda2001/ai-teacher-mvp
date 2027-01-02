import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from app import openmaic_auto_author as author
from tests.test_openmaic_visual_plan import response


@patch.dict(os.environ, LLM_BASE_URL="https://example.invalid", LLM_API_KEY="fake",
            LLM_MODEL=author.guided.MODEL)
class AutoAuthorTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "draft"
        self.page = self.root / "Heat.html"
        self.page.write_text("""
            <section id="concept"><h2>功率</h2>
            <div class="meta"><p>SECRET META</p></div>
            <p>功率描述单位时间内转移的能量，功率越大，转移得越快。</p>
            <div class="worked"><p>SECRET WORKED</p></div>
            <article class="question"><p>SECRET QUESTION</p>
            <div class="solution"><p>SECRET ANSWER</p></div></article>
            <p>说明<span class="answer">SECRET NESTED</span></p></section>""")
        texts = ["我们先把观察的时间固定下来。", "在这段时间里，能量转移了多少呢？",
                 "同样长的时间里，转移越多就越快。", "功率正是描述这种快慢的量。"]
        self.script = dict(teacher_script=[dict(text=t, source_ref="q1", scene="intro") for t in texts])
        self.plan = dict(schema=author.visual.SCHEMA, kp_id="concept", source_refs=["q1"],
                         mode="static", reason="比较快慢", objects=[
                             dict(type="text", role="given", x=60, y=100, id="a", text="相同时间")],
                         steps=[dict(speech_index=i, phase="explain", actions=[] if i else [
                             dict(type="show", target="a")]) for i in range(4)])
        self.post = Mock(side_effect=[response(self.script), response(self.plan)])

    def generate(self):
        return author.generate(self.page, "concept", self.out, post=self.post, root=self.root)

    def read(self):
        return author.load_verified(self.out, self.page, root=self.root)

    def test_source_cache_and_version(self):
        report = self.generate()
        self.assertEqual(report["status"], "generated", report)
        self.assertNotIn("SECRET", str(self.post.call_args_list))
        self.assertTrue(self.generate()["cached"])
        self.assertEqual(self.post.call_count, 2)
        context, spec, current = self.read()
        self.assertEqual(current["review_status"], "pending")
        self.assertEqual(context["visual_source"]["status"], "no_image")
        self.assertEqual(context["teacher_script"], self.script["teacher_script"])
        spec["reason"] = "替换"
        (self.out / "candidate.json").write_text(json.dumps(spec))
        with self.assertRaisesRegex(ValueError, "version_changed"):
            self.read()
        self.generate()
        self.page.write_text(self.page.read_text() + " ")
        with self.assertRaisesRegex(ValueError, "source_mismatch"):
            self.read()

    def test_layout_policy_invalidates_new_generation_but_preserves_old_drafts(self):
        report = self.generate()
        context, spec, _ = self.read()
        self.assertEqual(context["layout"]["presentation"], "semantic-layout/1")
        base = author.evidence_context(self.page, "concept", root=self.root)
        legacy = author._context(base, context["teacher_script"], legacy=True)
        (self.out / "context.json").write_text(json.dumps(legacy))
        with self.assertRaisesRegex(ValueError, "version_changed"):
            self.read()
        report["version"] = author._version(legacy, spec)
        (self.out / "report.json").write_text(json.dumps(report))
        self.assertEqual(self.read()[0], legacy)

    def test_untrusted_or_missing_source(self):
        for target in ("missing", "", "bad"):
            self.page.write_text('<section id="bad"><div class="answer"><p>SECRET</p></div></section>')
            result = author.generate(self.page, target, self.out, post=self.post, root=self.root)
            self.assertEqual(result["fallback"], "retain_original")
        self.post.assert_not_called()

    def test_no_verbatim_and_no_overlap(self):
        self.generate()
        context, spec, _ = self.read()
        self.script["teacher_script"][0]["text"] = context["source_quotes"][0]["text"]
        self.assertTrue(author._script_errors(self.script, context))
        spec["objects"].append(dict(spec["objects"][0], id="b"))
        spec["steps"][0]["actions"].append(dict(type="show", target="b"))
        self.assertIn("overlap", author._layout_errors(spec, context)[0])

    def test_shared_budget_blocks_visual(self):
        with patch.object(author.guided, "LIMIT", 0):
            self.assertEqual(self.generate()["errors"], ["budget_exceeded"])
        self.post.assert_not_called()

    def test_repair_keeps_raw_cache_and_audits_positions(self):
        self.plan["objects"].append(dict(self.plan["objects"][0], id="b", type="formula"))
        self.plan["steps"][0]["actions"].append(dict(type="show", target="b"))
        self.post = Mock(side_effect=[response(self.script), response(self.plan)])
        first = self.generate()
        context, spec, report = self.read()
        self.assertEqual(report["layout_adjustments"][0]["before"], [60, 100])
        self.assertFalse(author._layout_errors(spec, context))
        self.assertEqual(spec["steps"], self.plan["steps"])
        self.assertEqual(spec["objects"][1]["text"], self.plan["objects"][1]["text"])
        self.assertEqual(self.generate(), dict(first, cached=True))
        self.assertEqual(self.read()[1], spec)
        self.assertEqual(self.post.call_count, 2)
        report["layout_adjustments"][0]["after"][0] += 1
        (self.out / "report.json").write_text(json.dumps(report))
        with self.assertRaisesRegex(ValueError, "layout_audit_mismatch"):
            self.read()

    def test_repair_respects_geometry_moves_and_reveal(self):
        self.generate()
        context, spec, _ = self.read()
        spec["mode"] = "highlight"
        spec["steps"][1]["actions"] = [dict(type="highlight", target="a"),
                                     dict(type="move", target="a", dx=10, dy=0)]
        spec["objects"][0]["x"] = 950
        fixed, changes, errors = author._repair(spec, context)
        self.assertTrue(changes)
        self.assertFalse(errors)
        self.assertEqual(fixed["steps"], spec["steps"])
        self.assertEqual(spec["objects"][0]["x"], 950)
        spec["objects"].append(dict(id="full", type="rect", role="given", x=0, y=0,
                                    width=1000, height=600))
        spec["steps"][0]["actions"].append(dict(type="show", target="full"))
        self.assertTrue(author._repair_errors(spec, context))
        spec["objects"][0]["role"] = "answer"
        self.assertEqual(author._repair(spec, context), (spec, [], author._layout_errors(spec, context)))
        self.assertTrue(author._repair_errors(spec, context))
