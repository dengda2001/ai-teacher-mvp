import unittest

from app import openmaic_slide as slide
from app.openmaic_scenes import _slide_canvas


class SlideTests(unittest.TestCase):
    def test_parallel_formulas_wrap_between_complete_expressions(self):
        elements = slide.compose(["title", "a", "b", "prompt"], [
            ("运动", ""), ("速度 v = s/t　　路程 s = vt", ""), ("时间 t", ""), ("如何换算？", "")
        ], image={"type": "image"})
        self.assertIn("速度 v = s/t<br/>路程 s = vt", elements[1]["content"])

    def test_compact_comparison_breaks_between_term_and_description(self):
        elements = slide.compose(["title", "a", "b", "prompt"], [
            ("相变", ""), ("凝固　液态变成固态", ""), ("熔化　固态变成液态", ""), ("怎样判断？", "")
        ], layout="comparison")
        for element, term in zip(elements[1:3], ("凝固", "熔化"), strict=True):
            self.assertIn(term + "<br/><span", element["content"])
            self.assertNotIn("data-maic-reveal", element["content"])

    def test_generic_intents_preserve_targets_and_separate_answer_from_question(self):
        for intent, layout in (("explain", "concept"), ("compare", "comparison"),
                               ("question", "question"), ("derive", "derivation")):
            with self.subTest(intent=intent):
                content, ids = _slide_canvas(
                    "seed", "Title", "Given <x>", [{"rule": "Result", "observable": "Evidence"}],
                    {"prompt": "Why?", "expected": "secret"}, "private rubric", intent=intent,
                )
                elements = content["canvas"]["elements"]
                self.assertEqual([el["id"] for el in elements], list(ids.values()))
                self.assertIn("&lt;x&gt;", elements[1]["content"])
                self.assertIn("Why?", elements[3]["content"])
                self.assertNotIn("private rubric", str(content))
                self.assertNotIn("secret", str(content))
                for i, element in enumerate(elements):
                    self.assertIn(f'data-maic-layout="{layout}"', element["content"])
                    self.assertEqual('data-maic-reveal="cue"' in element["content"],
                                     i == 2 and intent in ("question", "derive"))
                    self.assertEqual('class="maic-reveal-cue"' in element["content"],
                                     i == 2 and intent in ("question", "derive"))

    def test_extreme_text_density_rejects_instead_of_clipping(self):
        with self.assertRaisesRegex(ValueError, "slide_text_too_dense"):
            slide.compose(["title", "body"], [("T", ""), ("例" * 5000, "")])

    def test_invalid_or_unavailable_art_never_becomes_an_image(self):
        for svg in ("", "<svg>", '<svg viewBox="0 0 10 10"><script/></svg>'):
            self.assertIsNone(slide.figure([{"inline_svg": svg}]))
        with self.assertRaisesRegex(ValueError, "slide_source_changed"):
            slide.bind_figures({"source": {"sha256": "changed"}}, {}, b"source")

    def test_early_speech_and_art_do_not_disclose_the_answer(self):
        from app.openmaic_scenes import _slide_actions

        relation = dict(inputs=["A", "B"], output="C", rule="A + B", observable="C is seven")
        question = dict(prompt="How much?", expected="seven")
        content, ids = _slide_canvas("sample", "Total", "The result is seven", [relation],
                                     question, "teacher rubric", intent="experiment")
        actions = _slide_actions("sample", relation, question, ids)
        self.assertEqual(len(actions), 8)
        self.assertNotIn("seven", str(actions[:4]))
        self.assertNotIn("teacher rubric", str(actions))
        self.assertNotIn("seven", content["canvas"]["elements"][1]["content"])
        self.assertIn('data-maic-reveal="cue"', content["canvas"]["elements"][2]["content"])
        svg = '<svg viewBox="0 0 40 20"><text>seven</text></svg>'
        self.assertIsNone(slide.figure([{"inline_svg": svg}], expected="seven"))
        self.assertNotEqual(slide.figure([{"inline_svg": svg}], seed="a")["id"],
                            slide.figure([{"inline_svg": svg}], seed="b")["id"])

    def test_new_book_only_uses_the_public_caption_s_own_illustration(self):
        from app.openmaic_conversion import _intro, _intro_figure

        svg = '<svg viewBox="0 0 40 20"><circle r="4"/></svg>'
        anchor = "/section/figure[1]/svg[1]"
        caption = "/section/figure[1]/figcaption[1]"
        source = dict(html=svg, items=[dict(anchor=anchor, teacher_only=False, start=0, end=len(svg))])
        assets = [dict(anchor=anchor, redrawn=False)]
        self.assertIsNone(_intro_figure(source, caption, assets, {"/section"}))
        self.assertIsNone(_intro_figure(source, "/section/p[1]", assets, set()))
        art = _intro_figure(source, caption, assets, set())
        content, actions, evidence = _intro("seed", "Heading", "Caption", None, assets=art)
        title, body, image = content["canvas"]["elements"]
        self.assertEqual(evidence["targets"], [title["id"], body["id"]])
        self.assertEqual(actions[2]["elementId"], body["id"])
        self.assertEqual(image["type"], "image")
        self.assertLess(body["left"] + body["width"], image["left"])
