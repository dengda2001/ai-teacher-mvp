"""MAIC-15C-6 source-bound drawing segment and isolated gateway mapping."""
import copy
import json
import re
import unittest

from api.openmaic import Gateway
from app.openmaic_scenes import generate_scene_plans
from scripts.openmaic_board_assignment import BOARD_ID, BoardRollout, add_visual, heat_board
from scripts.openmaic_local import RehearsalGateway
from scripts.openmaic_preview import course_input


def payload(segment):
    html = segment["interactive"]["html"]
    return json.loads(re.search(r'<script type="application/json" id="plan">(.*?)</script>', html, re.S)[1])


class VisualSyncTest(unittest.TestCase):
    def test_heat_visual_keeps_original_intro_board_and_simulation(self):
        kp = course_input("physics_heat")
        heat_board(kp)
        original = copy.deepcopy(kp["segments"])
        add_visual(kp)
        self.assertEqual([s["segment_id"] for s in kp["segments"]],
                         ["heat:seg:1", "heat:visual:sync", BOARD_ID, "heat:seg:2"])
        self.assertEqual([s["order"] for s in kp["segments"]], [1, 2, 3, 4])
        self.assertEqual(kp["segments"][0], original[0])
        self.assertEqual(kp["segments"][2], {**original[1], "order": 3})
        self.assertEqual(kp["segments"][3], {**original[2], "order": 4})
        drawing = kp["segments"][1]
        self.assertEqual(drawing["sourceRefs"], original[0]["sourceRefs"])
        self.assertEqual(drawing["sceneType"], "interactive")
        self.assertEqual(drawing["board"]["component"], "visual-plan")
        self.assertRegex(drawing["board"]["planVersion"], "^[0-9a-f]{64}$")
        self.assertRegex(drawing["board"]["interactionId"], "^svg-[0-9a-f]{16}$")
        self.assertNotIn("cue_user", drawing)
        plan = BoardRollout._build({"kp": kp, "segment": drawing}, 1, "")
        self.assertEqual(plan["role"], "board")
        self.assertEqual(plan["board"]["component"], "visual-plan")
        self.assertEqual(plan["board"]["anchorId"], "heat:visual:sync")
        self.assertEqual(plan["board"]["review"], "pending")
        self.assertTrue(plan["board"]["preview_only"])
        self.assertNotIn("cue_user", plan)
        actions = plan["scene"]["actions"]
        self.assertEqual([a["type"] for a in actions], ["widget_reveal", "speech"] * 3)
        data = payload(drawing)
        self.assertEqual([a["text"] for a in actions[1::2]], data["captions"])
        self.assertEqual([step["speech_index"] for step in data["steps"]], [0, 1, 2])
        self.assertEqual([t["speech_index"] for t in data["timeline"]], [0, 1, 2])
        self.assertEqual([len(step["actions"]) for step in data["steps"]], [2, 2, 2])

    def test_circles_visual_is_inserted_without_replacing_native_pages(self):
        kp = course_input("maths_circles")
        original = copy.deepcopy(kp["segments"])
        add_visual(kp)
        self.assertEqual([s["segment_id"] for s in kp["segments"]][:3],
                         ["circles:seg:1", "circles:visual:sync", "circles:seg:2"])
        self.assertEqual(kp["segments"][0], original[0])
        self.assertEqual(kp["segments"][2:],
                         [{**segment, "order": order} for order, segment in enumerate(original[1:], 3)])
        self.assertEqual([s["order"] for s in kp["segments"]], list(range(1, len(original) + 2)))
        drawing = kp["segments"][1]
        self.assertEqual(drawing["sourceRefs"], original[0]["sourceRefs"])
        self.assertEqual(drawing["board"]["component"], "visual-plan")
        plan = BoardRollout._build({"kp": kp, "segment": drawing}, 1, "")
        self.assertEqual(plan["board"]["component"], "visual-plan")
        self.assertEqual([a["type"] for a in plan["scene"]["actions"]],
                         ["widget_reveal", "speech"] * 3)
        # The existing guided-board page keeps its own anchor and source.
        generated = generate_scene_plans(kp, revision=1)["plans"]
        self.assertEqual(len(generated), len(original) + 1)
        self.assertEqual(generated[3]["segment_id"], "circles:seg:3")

    def test_gateway_mapping_requires_matching_visual_source(self):
        for book, prepare in (("physics_heat", heat_board), ("maths_circles", None)):
            with self.subTest(book=book):
                kp = course_input(book)
                original = Gateway.source_segments(kp)
                if prepare:
                    prepare(kp)
                add_visual(kp)
                self.assertEqual(RehearsalGateway.source_segments(kp), original)
                self.assertEqual(len(Gateway.source_segments(kp)), len(kp["segments"]))
                changed = copy.deepcopy(kp)
                changed["segments"][1]["sourceRefs"] = []
                self.assertEqual(len(RehearsalGateway.source_segments(changed)), len(kp["segments"]))

    def test_unknown_target_is_rejected(self):
        kp = course_input("physics_heat")
        kp["target"] = "unsupported"
        with self.assertRaisesRegex(ValueError, "unsupported drawing"):
            add_visual(kp)
