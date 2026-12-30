"""MAIC-15C-2B generic guided-board component tests."""
from __future__ import annotations

import copy
import unittest

from app import openmaic_guided_board as guided
from app import openmaic_scenes as native
from scripts import openmaic_guided_board_preview as preview


def _intro_plan() -> dict:
    from app.openmaic_board import slide_canvas

    content, ids = slide_canvas("seed", "Heat and electrical power", "Current transfers energy to a conductor.")
    return {
        "kp_id": "heat",
        "role": "intro",
        "title": "Heat and electrical power",
        "scene": {
            "id": "scene_intro",
            "stageId": "stage_x",
            "title": "Heat and electrical power",
            "order": 1,
            "type": "slide",
            "content": content,
            "actions": [{"type": "speech", "text": "Hello."}],
        },
        "scene_type": "slide",
        "anchors": ["/section#heat"],
        "assets": [],
        "evidence": {"action": {"type": "slide_walkthrough", "targets": list(ids.values())[:2]}},
        "playback_policy": {"effect_auto_clear_ms": 5000},
    }


def _course(spec: dict) -> dict:
    filament = copy.deepcopy(_intro_plan())
    filament.update(kp_id="filament", role="intro", title="Filament")
    filament["scene"] = dict(filament["scene"], order=2, id="scene_filament", title="Filament")
    return {
        "course_id": "physics_heat",
        "title": "Heating effect of an electric current",
        "source": {"path": "sample.html", "sha256": "a" * 64, "revision": "r1"},
        "cues": {},
        "plans": [_intro_plan(), filament],
    }


class GuidedBoardTest(unittest.TestCase):
    def setUp(self):
        self.spec = guided.load_spec(guided.DEFAULT_SPEC)

    def test_spec_validation(self):
        self.assertEqual(self.spec["schema"], "openmaic-guided-board/1")
        good = guided.compile_actions(self.spec)
        self.assertTrue(any(a["type"] == "speech" for a in good))
        self.assertTrue(any(a["type"] == "widget_reveal" for a in good))
        self.assertTrue(any(a["type"] == "widget_highlight" and a["target"] == "#part-sub-4" for a in good))
        for change, code in [
            (dict(schema="other"), "invalid_board_schema"),
            (dict(lines=[]), "invalid_board_lines"),
            (dict(steps=[]), "invalid_board_steps"),
            (dict(steps=[{"type": "speech", "text": "<b>x</b>"}]), "invalid_board_speech"),
            (dict(steps=[{"type": "reveal", "target": "missing"}]), "invalid_board_target"),
            (dict(steps=[{"type": "reveal", "target": "sub:99"}]), "invalid_board_target"),
            (dict(steps=[{"type": "unknown"}]), "invalid_board_step"),
            (dict(lines=[{"id": "a", "type": "text", "parts": ["x"]},
                          {"id": "a", "type": "text", "parts": ["y"]}]), "duplicate_board_line"),
            (dict(lines=[{"id": "a", "type": "text", "style": "bad", "parts": ["x"]}]), "invalid_board_style"),
            (dict(lines=[{"id": "a", "type": "latex", "parts": []}]), "invalid_board_parts"),
        ]:
            bad = copy.deepcopy(self.spec) | change
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                guided.validate_spec(bad)

    def test_html_and_targets_are_static_and_katex_ready(self):
        html = guided.render_html(self.spec)
        self.assertIn(guided.LATEX_HOST, html)
        self.assertIn('id="board-progress"', html)
        self.assertIn('id="laser"', html)
        for line in self.spec["lines"]:
            self.assertIn(f'id="line-{line["id"]}"', html)
            for index in range(len(line["parts"])):
                self.assertIn(f'id="part-{line["id"]}-{index}"', html)
        self.assertIn('data-latex="I^2 R"', html)
        self.assertNotIn("{{lines_html}}", html)
        targets = guided.all_targets(self.spec)
        self.assertEqual(targets[0], "#board-progress")
        for target in targets:
            self.assertTrue(native.selector_exists_in_html(html, target), target)

    def test_actions_follow_spec_order_and_plan_is_native_valid(self):
        actions = guided.compile_actions(self.spec)
        self.assertEqual(actions[0], {"type": "speech", "text": self.spec["steps"][0]["text"]})
        reveal_index = next(i for i, a in enumerate(actions) if a["type"] == "widget_reveal")
        self.assertEqual(actions[reveal_index], {"type": "widget_reveal", "target": "#line-heading"})
        self.assertIn({"type": "widget_highlight", "target": "#part-sub-4"}, actions)
        plan = guided.build_plan(_intro_plan(), self.spec)
        self.assertEqual(plan["role"], "board")
        self.assertEqual(plan["scene"]["type"], "interactive")
        self.assertEqual(plan["scene"]["content"]["widgetType"], "diagram")
        self.assertIn(guided.LATEX_HOST, plan["scene"]["content"]["html"])
        evidence = plan["evidence"]["action"]
        self.assertEqual(evidence["type"], "interactive_experiment")
        self.assertEqual(evidence["targets"][0], "#board-progress")
        self.assertEqual(evidence["variables"][0]["name"], "progress")
        self.assertEqual(plan["board"]["component"], "guided-board")
        checked = copy.deepcopy(plan)
        for index, action in enumerate(checked["scene"]["actions"]):
            action["id"] = f"act_{index:02d}"
        diagnostics = []
        native._validate_scene(checked, diagnostics)
        self.assertEqual(diagnostics, [])

    def test_any_spec_compiles_without_course_specific_code(self):
        other = {
            "schema": "openmaic-guided-board/1",
            "kp_id": "filament",
            "title": "Resistance and temperature",
            "intro": "Watch the steps for any other knowledge point.",
            "lines": [
                {"id": "l1", "type": "text", "style": "heading", "parts": ["A different topic"]},
                {"id": "l2", "type": "latex", "parts": ["R", "=", "V / I"]},
            ],
            "steps": [{"type": "reveal", "target": "l1"}, {"type": "speech", "text": "Explain it."},
                      {"type": "reveal", "target": "l2"}],
        }
        course = _course(other)
        before = copy.deepcopy(course["plans"][0])
        plan = guided.insert_board(course, other)
        self.assertIs(course["plans"][2], plan)
        self.assertEqual(plan["kp_id"], "filament")
        self.assertEqual(plan["board"]["parts"], 4)
        self.assertEqual(course["plans"][0], before)
        with self.assertRaisesRegex(ValueError, "board_already_present"):
            guided.insert_board(course, other)

    def test_preview_build_keeps_source_document(self):
        document = {"contractVersion": "0.35.0", "courses": [_course(self.spec)]}
        original = copy.deepcopy(document)
        result = preview.build(document, self.spec)
        self.assertEqual(document, original)
        course = result["courses"][0]
        self.assertEqual(len(course["plans"]), 3)
        self.assertEqual(course["plans"][1]["role"], "board")
        self.assertEqual(course["plans"][1]["scene"]["type"], "interactive")
        self.assertEqual(course["report"]["board_scene"]["component"], "guided-board")
        self.assertEqual(course["report"]["board_scene"]["parts"], 20)


    def test_theme_animation_tokens_and_template_version(self):
        defaults = guided.config(self.spec)
        self.assertEqual(defaults["theme"], guided.DEFAULT_THEME)
        self.assertEqual(defaults["animation"], guided.DEFAULT_ANIMATION)
        default_html = guided.render_html(self.spec)
        self.assertIn(f'<meta name="guided-board-template" content="{guided.TEMPLATE_VERSION}">', default_html)
        self.assertIn('data-reveal="wipe"', default_html)
        self.assertIn("--board-bg:#ffffff", default_html)
        self.assertNotIn("{{", default_html)

        custom = copy.deepcopy(self.spec)
        custom["theme"] = {
            "bg": "#0f172a", "fg": "#f8fafc", "accent": "#22c55e",
            "laser": "#38bdf8", "fontFamily": "Georgia", "radius": "8px",
        }
        custom["animation"] = {
            "reveal": "fade", "revealMs": 800, "staggerMs": 120,
            "sweepMs": 300, "focusMs": 1000, "pointer": "none",
        }
        html = guided.render_html(custom)
        self.assertIn("--board-bg:#0f172a", html)
        self.assertIn("--board-font:Georgia", html)
        self.assertIn("--reveal-ms:800ms", html)
        self.assertIn('data-reveal="fade"', html)
        self.assertIn('"revealMs":800', html)
        self.assertIn('"pointer":"none"', html)
        plan = guided.build_plan(_intro_plan(), custom)
        meta = plan["board"]
        self.assertEqual(meta["template_version"], guided.TEMPLATE_VERSION)
        self.assertEqual(meta["template_sha256"], guided.template_fingerprint()["template_sha256"])
        self.assertEqual(meta["spec_sha256"], guided.spec_fingerprint(custom))
        self.assertIn("guided-board-template", plan["scene"]["content"]["html"])
        default_plan = guided.build_plan(_intro_plan(), self.spec)
        self.assertNotEqual(default_plan["board"]["spec_sha256"], meta["spec_sha256"])
        self.assertEqual(default_plan["board"]["template_sha256"], meta["template_sha256"])

        for change, code in [
            (dict(theme={"bg": "#fff;}{"}), "invalid_board_theme"),
            (dict(theme={"unknown": "#fff"}), "invalid_board_theme"),
            (dict(theme={"bg": ""}), "invalid_board_theme"),
            (dict(theme={"bg": "<script>"}), "invalid_board_theme"),
            (dict(animation={"reveal": "spin"}), "invalid_board_animation"),
            (dict(animation={"revealMs": 10}), "invalid_board_animation"),
            (dict(animation={"revealMs": True}), "invalid_board_animation"),
            (dict(animation={"pointer": "underline"}), "invalid_board_animation"),
            (dict(animation={"pointer": "laser", "extra": 1}), "invalid_board_animation"),
        ]:
            bad = copy.deepcopy(self.spec) | change
            with self.subTest(change=change, code=code), self.assertRaisesRegex(ValueError, code):
                guided.validate_spec(bad)

    def test_extra_targets_and_bad_reference_rejected(self):
        spec = copy.deepcopy(self.spec)
        spec["steps"].append({"type": "focus", "target": "question:9"})
        with self.assertRaisesRegex(ValueError, "invalid_board_target"):
            guided.validate_spec(spec)
        spec = copy.deepcopy(self.spec)
        spec["actions"] = []  # unknown top-level field
        with self.assertRaisesRegex(ValueError, "invalid_board_fields"):
            guided.validate_spec(spec)


if __name__ == "__main__":
    unittest.main()
