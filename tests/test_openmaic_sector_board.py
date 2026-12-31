import base64
import copy
import re
import unittest

from app import openmaic_guided_board as guided
from app.openmaic_scenes import generate_scene_plans, validate_scene_plan
from scripts.openmaic_preview import course_input
from scripts.openmaic_sector_board import SPEC, decorate, source_svg


class SectorBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plans = generate_scene_plans(course_input("maths_circles"), revision=1)["plans"]

    def test_original_and_learning_path_unchanged(self):
        before = copy.deepcopy(self.plans)
        decorated = decorate(self.plans)
        self.assertEqual(before, self.plans)
        self.assertEqual(decorated[:2] + decorated[3:], before[:2] + before[3:])
        board = decorated[2]
        self.assertFalse(validate_scene_plan(board))
        self.assertEqual(board["scene"]["id"], before[2]["scene"]["id"])
        self.assertEqual({**board["evidence"], "action": None}, {**before[2]["evidence"], "action": None})
        self.assertEqual(decorated, decorate(self.plans))

    def test_source_and_reveal_order(self):
        plan = decorate(self.plans)[2]
        html = plan["scene"]["content"]["html"]
        raw = base64.b64decode(re.search('base64,([^"]+)', html)[1], validate=True)
        self.assertEqual(raw, source_svg(plan["board"]["source_refs"][0]))
        self.assertEqual(html.count('<i hidden style='), 8)
        actions = plan["scene"]["actions"]
        self.assertEqual([a["target"] for a in actions[::2]],
                         ["#" + part for part in re.findall('id="(part-[^"]+)"', html)])
        self.assertEqual(len(actions), 16)
        for action in actions[1::2]:
            self.assertEqual(action["type"], "speech")
            self.assertNotIn("90", action["text"])

    def test_reject_incorrect_source_or_marker(self):
        changed = copy.deepcopy(self.plans)
        for ref in changed[2]["evidence"]["sourceRefs"]:
            ref["sha256"] = "0"*64
        with self.assertRaisesRegex(ValueError, "board_anchor_mismatch"):
            decorate(changed)
        spec = guided.load_spec(SPEC)
        ref = spec["source_refs"][0]
        with self.assertRaisesRegex(ValueError, "board_source_changed"):
            guided.render_html(spec, source_svg=b"<svg/>")
        ref["points"][0][0] = 281
        with self.assertRaisesRegex(ValueError, "invalid_board_points"):
            guided.render_html(spec, source_svg=source_svg(ref))
