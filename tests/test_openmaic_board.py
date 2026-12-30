"""MAIC-15C-2A dynamic board scene tests."""
from __future__ import annotations

import copy
import unittest

from app import openmaic_board as board
from app import openmaic_scenes as native
from scripts import openmaic_board_preview as preview


def _intro_plan() -> dict:
    content, ids = board.slide_canvas("seed", "Heat and electrical power", "Current transfers energy to a conductor.")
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


def _course() -> dict:
    filament = _intro_plan()
    filament.update(kp_id="filament", role="intro", title="Filament")
    filament["scene"] = dict(filament["scene"], order=2, id="scene_filament", title="Filament")
    return {
        "course_id": "physics_heat",
        "title": "Heating effect of an electric current",
        "source": {"path": "sample.html", "sha256": "a" * 64, "revision": "r1"},
        "cues": {},
        "plans": [_intro_plan(), filament],
    }


class BoardSceneTest(unittest.TestCase):
    def setUp(self):
        self.spec = board.load_spec(board.DEFAULT_SPEC)

    def test_board_plan_uses_native_actions_in_teaching_order(self):
        intro = _intro_plan()
        plan = board.build_board_plan(intro, self.spec)
        actions = plan["scene"]["actions"]
        kinds = [action["type"] for action in actions]
        self.assertEqual(plan["role"], "board")
        self.assertEqual(plan["scene_type"], "slide")
        self.assertEqual(len(plan["scene"]["content"]["canvas"]["elements"]), 2)
        self.assertEqual(kinds[0], "speech")
        self.assertIn("spotlight", kinds)
        self.assertIn("laser", kinds)
        self.assertIn("wb_open", kinds)
        self.assertLess(kinds.index("wb_open"), kinds.index("wb_draw_text"))
        self.assertEqual(kinds.count("wb_draw_latex"), 3)
        self.assertEqual([a["latex"] for a in actions if a["type"] == "wb_draw_latex"],
                         ["P = V I", "V = I R", "P = (I R)\\, I = I^2 R"])
        self.assertIn("wb_draw_line", kinds)
        self.assertEqual(kinds[-1], "speech")
        question = next(a for a in actions if a["type"] == "wb_draw_text" and "Think first" in a["content"])
        for option in ("A) same", "B) 2 times", "C) 4 times", "D) 8 times"):
            self.assertIn(option, question["content"])
        self.assertNotIn("correct answer", str(actions).lower())
        # Speech precedes the formula it introduces.
        for latex in ("P = V I", "V = I R", "P = (I R)\\, I = I^2 R"):
            index = next(i for i, a in enumerate(actions) if a.get("latex") == latex)
            self.assertEqual(actions[index - 1]["type"], "speech")
        # Native scene validation accepts the generated slide.
        checked = copy.deepcopy(plan)
        for i, action in enumerate(checked["scene"]["actions"]):
            action["id"] = f"act_{i:02d}"
        diagnostics = []
        native._validate_scene(checked, diagnostics)
        self.assertEqual(diagnostics, [])

    def test_insert_board_is_positioned_after_intro_and_idempotent(self):
        course = _course()
        before = copy.deepcopy(course["plans"][0])
        plan = board.insert_board(course, self.spec)
        self.assertIs(course["plans"][1], plan)
        self.assertEqual(plan["role"], "board")
        self.assertEqual(course["plans"][0], before)
        self.assertEqual([p["kp_id"] for p in course["plans"]], ["heat", "heat", "filament"])
        with self.assertRaisesRegex(ValueError, "board_already_present"):
            board.insert_board(course, self.spec)

    def test_preview_build_keeps_source_document_and_validates(self):
        document = {"contractVersion": "0.35.0", "courses": [_course()]}
        original = copy.deepcopy(document)
        result = preview.build(document, self.spec)
        self.assertEqual(document, original)
        course = result["courses"][0]
        self.assertEqual(len(course["plans"]), 3)
        plan = course["plans"][1]
        self.assertEqual(plan["role"], "board")
        self.assertTrue(course["report"]["board_scene"]["preview_only"])
        self.assertEqual(course["report"]["board_scene"]["whiteboard_actions"],
                         sum(1 for a in plan["scene"]["actions"] if a["type"].startswith("wb_")))
        self.assertEqual(plan["scene"]["order"], 2)
        self.assertEqual(course["plans"][2]["scene"]["order"], 3)

    def test_generic_spec_schema_validation(self):
        self.assertEqual(self.spec["schema"], "openmaic-board/1")
        self.assertTrue(self.spec["actions"])
        for change, code in [
            (dict(schema="openmaic-board/2"), "invalid_board_schema"),
            (dict(title=""), "invalid_board_fields"),
            (dict(actions=[]), "invalid_board_actions"),
            (dict(actions=[{"type": "speech", "text": "Only speech."}]), "board_requires_whiteboard_draw"),
        ]:
            bad = copy.deepcopy(self.spec) | change
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                board.validate_spec(bad)
        other = copy.deepcopy(self.spec)
        other["kp_id"] = "filament"
        other["title"] = "Any other knowledge point"
        other["actions"] = [{"type": "speech", "text": "Hello."}, {"type": "wb_open"},
                            {"type": "wb_draw_text", "x": 1, "y": 2, "content": "Note"}]
        course = _course()
        filament = board.insert_board(course, other)
        self.assertEqual(filament["kp_id"], "filament")
        self.assertEqual(filament["role"], "board")

    def test_rejects_unknown_actions_and_missing_anchor(self):
        template = copy.deepcopy(self.spec)
        template["actions"].insert(0, {"type": "foo"})
        with self.assertRaisesRegex(ValueError, "unsupported_board_action"):
            board.build_board_plan(_intro_plan(), template)
        course = _course()
        template = copy.deepcopy(self.spec)
        template["kp_id"] = "missing"
        with self.assertRaisesRegex(ValueError, "board_anchor_missing"):
            board.insert_board(course, template)


if __name__ == "__main__":
    unittest.main()
