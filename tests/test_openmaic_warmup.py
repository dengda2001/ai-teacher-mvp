"""MAIC-15D-0 heat practice warm-up single concept check tests."""
from __future__ import annotations

import copy
import unittest

from app import openmaic_warmup as warmup
from scripts import openmaic_warmup_preview as preview


def _course() -> dict:
    def plan(kp, role, order, kind="interactive"):
        content = ({"type": "interactive", "html": "<main></main>", "url": "", "widgetType": "diagram"}
                   if kind == "interactive" else {"type": "slide", "canvas": {"elements": []}})
        return {
            "kp_id": kp, "role": role, "title": f"{kp} {role}", "scene_type": kind,
            "source_revision": "source-r1", "source_order": order,
            "scene": {"id": f"scene_{kp}_{role}", "stageId": "stage_x", "title": f"{kp} {role}",
                      "order": order, "type": kind, "content": content, "actions": []},
            "anchors": [f"/section#{kp}"], "assets": [],
            "evidence": {"action": {"type": "slide_walkthrough" if kind == "slide" else "interactive_experiment"}},
            "upstream_snapshot": "de331b9dcccf62d51475637292b091ef61f2c6c3",
            "status": "validated", "playback_policy": {"effect_auto_clear_ms": 5000},
        }
    return {"course_id": "physics_heat", "title": "Heating effect",
            "course_version": "v1", "rehearsal_sha256": "v1",
            "source": {"path": "x.html", "sha256": "a" * 64, "revision": "source-r1"},
            "plans": [plan("heat", "intro", 1, "slide"), plan("heat", "reading", 2),
                      plan("heat", "practice", 3), plan("filament", "intro", 4, "slide"),
                      plan("filament", "practice", 5)]}


class WarmupSpecTest(unittest.TestCase):
    def test_default_question_is_single_with_anchors_and_local_feedback(self):
        warmup.validate_spec(warmup.WARMUP)
        question = warmup.native_question()
        self.assertEqual(question["type"], "single")
        self.assertTrue(2 <= len(question["options"]) <= 4)
        self.assertEqual(set(question), {"id", "type", "question", "options", "points"})
        for key in ("answer", "analysis", "commentPrompt", "feedback"):
            self.assertNotIn(key, question)
        fixture = warmup.client_fixture()
        self.assertEqual(fixture["correct"], "C")
        self.assertEqual(set(fixture["feedback"]), {"A", "B", "C", "D"})
        self.assertEqual([v for v, item in fixture["feedback"].items() if item["correct"]], ["C"])
        self.assertIn("squared", fixture["feedback"]["B"]["text"])
        self.assertIn("four times", fixture["feedback"]["C"]["text"])
        self.assertIn("cube law", fixture["feedback"]["D"]["text"])
        self.assertEqual(warmup.WARMUP["anchors"][0]["selector"], "#cue165")
        self.assertIn("P = VI = I²R", warmup.WARMUP["anchors"][0]["quote"])
        self.assertEqual(len(warmup.WARMUP["anchors"]), 1)

    def test_validation_rejects_bad_specs(self):
        base = warmup.WARMUP
        bad_options = copy.deepcopy(base)
        bad_options["question"]["options"] = bad_options["question"]["options"][:1]
        bad_feedback = copy.deepcopy(base)
        bad_feedback["feedback"]["B"]["correct"] = True
        bad_keys = copy.deepcopy(base)
        bad_keys["question"]["answer"] = ["C"]
        bad_anchor = copy.deepcopy(base)
        bad_anchor["anchors"] = []
        bad_missing_feedback = copy.deepcopy(base)
        del bad_missing_feedback["feedback"]["D"]
        for bad, code in [
            (dict(base, schema="other"), "invalid_warmup_schema"),
            (bad_options, "invalid_warmup_options"),
            (bad_feedback, "invalid_warmup_feedback"),
            (bad_missing_feedback, "invalid_warmup_feedback"),
            (bad_keys, "invalid_warmup_question"),
            (bad_anchor, "invalid_warmup_anchors"),
            (dict(base, expected="x"), "invalid_warmup_fields"),
        ]:
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                warmup.validate_spec(bad)

    def test_warmup_session_local_feedback_retry_and_binding(self):
        session = warmup.WarmupSession(owner="student-2", course_version="v1")
        self.assertEqual(session.state()["formal_events"], 0)
        wrong = session.select("student-2", "v1", "B")
        self.assertFalse(wrong["correct"])
        self.assertIn("current is squared", wrong["feedback"])
        self.assertEqual(wrong["formal_events"], 0)
        right = session.select("student-2", "v1", "C")
        self.assertTrue(right["correct"])
        self.assertIn("P = I²R", right["feedback"])
        self.assertEqual(session.state()["retries"], 0)
        reset = session.retry("student-2", "v1")
        self.assertIsNone(reset["selected"])
        self.assertEqual(reset["retries"], 1)
        self.assertEqual(reset["formal_events"], 0)
        self.assertEqual(session.formal_events, [])
        with self.assertRaisesRegex(ValueError, "warmup_option_invalid"):
            session.select("student-2", "v1", "Z")
        with self.assertRaisesRegex(PermissionError, "warmup_binding"):
            session.select("student-3", "v1", "C")
        with self.assertRaisesRegex(PermissionError, "warmup_binding"):
            session.select("student-2", "v2", "C")
        with self.assertRaisesRegex(ValueError, "warmup_owner_required"):
            warmup.WarmupSession(owner="", course_version="v1")
        with self.assertRaisesRegex(ValueError, "warmup_version_required"):
            warmup.WarmupSession(owner="student-2", course_version="")

    def test_insert_warmup_before_practice_and_preview_isolated(self):
        course = _course()
        before = copy.deepcopy(course["plans"])
        plan = warmup.insert_warmup(course)
        roles = [(p["kp_id"], p["role"]) for p in course["plans"][:4]]
        self.assertEqual(roles, [("heat", "intro"), ("heat", "reading"), ("heat", "warmup"), ("heat", "practice")])
        self.assertIs(course["plans"][2], plan)
        self.assertEqual(plan["scene"]["type"], "quiz")
        self.assertEqual(plan["scene"]["content"]["type"], "quiz")
        self.assertEqual(len(plan["scene"]["content"]["questions"]), 1)
        self.assertEqual(plan["scene"]["content"]["questions"][0]["type"], "single")
        self.assertEqual(len(plan["scene"]["content"]["questions"][0]["options"]), 4)
        self.assertEqual(plan["role"], "warmup")
        self.assertEqual(plan["evidence"]["action"]["type"], "warmup_quiz")
        self.assertFalse(plan["evidence"]["action"]["formal_events"])
        self.assertEqual(plan["anchors"], warmup.WARMUP["anchors"])
        self.assertEqual(plan["warmup"]["question_version"], warmup.WARMUP["version"])
        self.assertEqual([p["scene"]["order"] for p in course["plans"]], [1, 2, 3, 4, 5, 6])
        # Other plans' content is untouched; original practice keeps its content.
        self.assertEqual(course["plans"][3]["scene"]["content"], before[2]["scene"]["content"])
        self.assertNotEqual(course["course_version"], "v1")
        with self.assertRaisesRegex(ValueError, "warmup_already_present"):
            warmup.insert_warmup(course)

        document = {"contractVersion": "0.35.0", "courses": [_course()]}
        original = copy.deepcopy(document)
        built = preview.build(document)
        self.assertEqual(document, original)
        built_course = built["courses"][0]
        warmups = [p for p in built_course["plans"] if p["role"] == "warmup"]
        self.assertEqual(len(warmups), 1)
        self.assertEqual(built_course["report"]["warmup"]["question_id"], "heat-warmup-single-v1")
        self.assertFalse(built_course["report"]["warmup"]["formal_events"])
        self.assertEqual(built_course["report"]["warmup"]["before_role"], "practice")

    def test_insert_requires_practice_anchor(self):
        course = _course()
        course["plans"] = [p for p in course["plans"] if p["role"] != "practice"]
        with self.assertRaisesRegex(ValueError, "warmup_anchor_missing"):
            warmup.insert_warmup(course)


if __name__ == "__main__":
    unittest.main()
