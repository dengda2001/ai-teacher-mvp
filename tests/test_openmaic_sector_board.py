import base64
import copy
from html import unescape
from itertools import combinations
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
        self.assertEqual(len(decorated), 10)
        for original, candidate in zip(before, decorated, strict=True):
            for key in ("segment_id", "intent", "segment_index", "target", "revision"):
                self.assertEqual(original[key], candidate[key])
            for key in ("id", "order", "stageId"):
                self.assertEqual(original["scene"][key], candidate["scene"][key])
            if candidate["segment_id"] != "circles:seg:3":
                self.assertEqual(original["evidence"], candidate["evidence"])
            self.assertFalse(validate_scene_plan(candidate))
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

    def test_all_pages_have_chinese_teaching_and_compact_slide_targets(self):
        plans = decorate(self.plans)
        slides = 0
        for plan in plans:
            scene = plan["scene"]
            self.assertRegex(scene["title"], "[一-龥]")
            for action in scene["actions"]:
                for field in ("text", "content"):
                    if field in action:
                        self.assertRegex(action[field], "[一-龥]")
                        self.assertNotRegex(action[field], r"教案|反馈：|先想一想：|rel_|prediction|seg:")
                        self.assertLessEqual(len(action[field]), 90)
            if scene["type"] != "slide":
                continue
            slides += 1
            canvas = scene["content"]["canvas"]
            for a, b in combinations(canvas["elements"], 2):
                self.assertTrue(any(a[pos]+a[dim] <= b[pos] or b[pos]+b[dim] <= a[pos]
                                    for pos, dim in (("top", "height"), ("left", "width"))))
            elements = [e for e in canvas["elements"] if e["type"] == "text"]
            self.assertEqual(len(elements), 4)
            for element, visual, speech in zip(elements, scene["actions"][::2], scene["actions"][1::2], strict=True):
                self.assertEqual(visual["elementId"], element["id"])
                self.assertEqual(speech["type"], "speech")
                label = unescape(re.sub("<[^>]*>", "", element["content"]))
                self.assertNotEqual(label, speech["text"].rstrip("。"))
                self.assertNotRegex(label, r"反馈|教案|关系：|[a-zA-Z]{5,}")
                size = int(re.search(r"font-size:(\d+)px", element["content"])[1])
                self.assertGreaterEqual(size, 24)
                self.assertLessEqual(element["top"] + element["height"], 562.5)
                self.assertLessEqual(element["left"] + element["width"], canvas["viewportSize"])

        self.assertEqual(slides, 8)
        self.assertIn("弧长", plans[3]["display_prompt"])
        self.assertEqual(plans[3]["scene"]["content"], self.plans[3]["scene"]["content"])


    def test_native_illustrations_and_only_derivations_wait_for_a_cue(self):
        plans = decorate(self.plans)
        for index in (1, 4, 7):
            elements = plans[index]["scene"]["content"]["canvas"]["elements"]
            image, = [el for el in elements if el["type"] == "image"]
            self.assertTrue(image["src"].startswith("data:image/svg+xml;base64,"))
            self.assertTrue(image["fixedRatio"])
            self.assertLessEqual(image["left"] + image["width"], 1000)
            self.assertEqual(image, self.plans[index]["scene"]["content"]["canvas"]["elements"][-1])
        for i in (0, 1, 4, 5, 6, 7, 8, 9):
            elements = plans[i]["scene"]["content"]["canvas"]["elements"]
            hidden = [el["id"] for el in elements if 'data-maic-reveal="cue"' in el.get("content", "")]
            self.assertEqual(hidden, [elements[2]["id"]] if i in (4, 8, 9) else [])
