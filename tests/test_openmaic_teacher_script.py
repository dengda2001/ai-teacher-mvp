"""MAIC-15A teacher script tests: context, validation, cache/retry/fallback, apply."""
from __future__ import annotations

import copy
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import openmaic_new_book as book
from app import openmaic_scenes as native
from app import openmaic_teacher_script as script_mod
from scripts import openmaic_pilot as pilot


CUE_TEXTS = [
    "Length",
    "Current transfers energy to a conductor when it flows through a metal wire.",
    "Collisions with the lattice make the atoms vibrate and heat the wire.",
]


def _slide_plan(title: str = "Heating", order: int = 1) -> dict:
    content, _ = native._slide_canvas(
        "seed", title, "Current transfers energy to a conductor.",
        [dict(rule="P = VI", observable="")], dict(prompt=""), "",
    )
    content["canvas"]["elements"] = content["canvas"]["elements"][:2]
    return {
        "kp_id": "topic", "role": "intro",
        "scene": {
            "id": "scene_intro", "stageId": "stage_x", "title": title,
            "order": order, "type": "slide", "content": content, "actions": [],
        },
        "scene_type": "slide",
        "evidence": {"action": {"type": "slide_walkthrough", "targets": []}},
    }


def _simulation_plan(order: int = 2) -> dict:
    html = (
        '<!DOCTYPE html><html><body>'
        '<input id="current-slider" type="range" min="0.5" max="5" step="0.5" value="2">'
        '<input id="resistance-slider" type="range" min="5" max="50" step="5" value="20">'
        '<span id="power-display"></span><p id="power-formula" hidden></p>'
        "</body></html>"
    )
    return {
        "kp_id": "topic", "role": "simulation",
        "scene": {
            "id": "scene_simulation", "stageId": "stage_x", "title": "Heating",
            "order": order, "type": "interactive",
            "content": {"type": "interactive", "html": html, "widgetType": "simulation",
                        "widgetConfig": {"type": "simulation", "description": "Demo simulation."}},
            "actions": [],
        },
        "scene_type": "interactive",
        "evidence": {
            "action": {
                "type": "interactive_experiment", "widgetType": "simulation",
                "targets": ["#current-slider", "#resistance-slider", "#power-display", "#power-formula"],
                "hiddenTargets": ["#power-formula"],
                "variables": [
                    {"name": "current_a", "min": 0.5, "max": 5, "step": 0.5, "default": 2, "unit": "A"},
                    {"name": "resistance_ohm", "min": 5, "max": 50, "step": 5, "default": 20, "unit": "Ω"},
                ],
                "constraints": [
                    {"id": "pos_current", "rule": "0.5 <= current_a <= 5", "description": "Current range."},
                ],
            }
        },
    }


def _reading_plan(order: int = 3) -> dict:
    html = (
        '<!DOCTYPE html><html><body>'
        '<input id="size" type="range" min="14" max="28" step="1" value="17">'
        '<main id="reading"><p id="cue1">Length</p>'
        '<p id="cue2">Current transfers energy to a conductor when it flows through a metal wire.</p>'
        '<p id="cue3">Collisions with the lattice make the atoms vibrate and heat the wire.</p>'
        "</main></body></html>"
    )
    return {
        "kp_id": "topic", "role": "reading",
        "scene": {
            "id": "scene_reading", "stageId": "stage_x", "title": "Heating",
            "order": order, "type": "interactive",
            "content": {"type": "interactive", "html": html, "widgetType": "diagram", "url": ""},
            "actions": [],
        },
        "scene_type": "interactive",
        "evidence": {
            "action": {
                "type": "interactive_experiment",
                "targets": ["#size", "#reading", "#cue1", "#cue2", "#cue3"],
                "variables": [{"name": "size", "min": 14, "max": 28, "step": 1, "default": 17}],
                "constraints": [{"id": "font", "rule": "14 <= size <= 28", "description": "Text size."}],
            }
        },
    }


def _course(with_simulation: bool = True) -> tuple[dict, dict]:
    plans = [_slide_plan()]
    if with_simulation:
        plans.append(_simulation_plan())
    plans.append(_reading_plan(order=len(plans) + 1))
    course = {
        "course_id": "demo", "title": "Heating demo",
        "source": {"path": "sample.html", "sha256": "a" * 64, "revision": "r1"},
        "cues": {"topic": "#cue2"},
        "plans": plans,
    }
    narration = [
        {"anchor": f"/p[{i}]", "target": f"#cue{i + 1}", "quote": text}
        for i, text in enumerate(CUE_TEXTS)
    ]
    return course, {"topic": {"narration": narration}}


def _good_script(spec: dict) -> dict:
    cues = [cue["selector"] for cue in spec["cues"]]
    reading = [
        {"type": "speech", "text": "Now look closely at the mechanism described on this page."},
        {"type": "widget_highlight", "target": cues[1]},
        {"type": "speech", "text": "A current is a flow of charges, and each moving charge carries energy through the metal."},
    ]
    if len(cues) > 2 and min(4, len(cues) - 1) >= 2:
        reading.extend([
            {"type": "widget_highlight", "target": cues[2]},
            {"type": "speech", "text": "When those charges collide with the lattice, the atoms vibrate faster and the wire warms up. That answers our question."},
        ])
    else:
        reading[-1] = {
            "type": "speech",
            "text": "When those charges collide with the lattice, the atoms vibrate faster and the wire warms up. That answers our question.",
        }
    scenes = {
        "intro": {"actions": [
            {"type": "spotlight", "target": "title"},
            {"type": "speech", "text": "Today we ask a simple question: when current flows, where does the heat actually come from?"},
            {"type": "laser", "target": "body"},
            {"type": "speech", "text": "This sentence gives us the starting point. Keep the question in mind as we unpack it."},
        ]},
        "reading": {"actions": reading},
    }
    if spec["simulation"] is not None:
        scenes["simulation"] = {"actions": [
            {"type": "widget_highlight", "target": "#current-slider"},
            {"type": "speech", "text": "Start with the current slider. Notice that the heating power depends on two quantities."},
            {"type": "widget_setState", "state": {"current_a": 1}},
            {"type": "speech", "text": "At one ampere through this resistance, the power reading is small."},
            {"type": "widget_setState", "state": {"current_a": 2}},
            {"type": "widget_reveal", "target": "#power-formula"},
            {"type": "widget_annotation", "target": "#power-formula", "content": "The relation behind the number."},
            {"type": "speech", "text": "Doubling the current makes the power four times larger, because current is squared."},
        ]}
    return {
        "question": "Why does a wire heat up when a current flows through it?",
        "understand": "Moving charges collide with the metal lattice and increase its vibration, which is heating.",
        "takeaway": "Heating comes from collisions between moving charges and the lattice.",
        "scenes": scenes,
    }


def _response(script: dict, *, model: str = script_mod.MODEL, usage=(900, 320), finish="stop") -> dict:
    return {
        "choices": [{"finish_reason": finish, "message": {"content": json.dumps(script)}}],
        "model": model,
        "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]},
    }


class TeacherScriptUnitTest(unittest.TestCase):
    def setUp(self):
        self.course, self.lesson = _course()
        self.specs = script_mod.build_specs(self.course, self.lesson)

    def test_rejects_announcing_curriculum_and_answering_the_experiment(self):
        spec = dict(self.specs[0], target="heat")
        script = _good_script(spec)
        script["scenes"]["intro"]["actions"][1]["text"] = "Our first knowledge point is called Heat."
        issues = script_mod.validate_script(script, spec)
        for reason in ("announcing metadata", "leave the experiment", "unanswered prediction", "predicted result"):
            self.assertTrue(any(reason in issue for issue in issues), issues)

    def test_offline_revision_retains_validated_non_heat_speech_and_actions(self):
        spec = self.specs[0]
        script = _good_script(spec)
        self.course["teacher_script"] = script_mod.apply_scripts(
            self.course, self.specs, {"topic": {"status": "generated", "script": script}}
        )
        retained = script_mod.revise_heat(self.course, self.specs)["results"]["topic"]
        self.assertEqual(retained["script"], script)
        self.assertEqual(retained["usage"], [0, 0])

    def test_context_exposes_only_public_scene_inventory(self):
        context = script_mod.public_context(self.course, self.specs, 0)
        self.assertEqual(context["course"]["session"], {"index": 1, "total": 1, "is_first": True, "is_last": True})
        self.assertEqual(context["kp"]["target"], "topic")
        self.assertEqual(context["kp"]["key_point"], CUE_TEXTS[1])
        roles = [scene["role"] for scene in context["kp"]["scenes"]]
        self.assertEqual(roles, ["intro", "simulation", "reading"])
        intro = context["kp"]["scenes"][0]
        self.assertEqual([item["ref"] for item in intro["elements"]], ["title", "body"])
        simulation = context["kp"]["scenes"][1]
        self.assertIn("description", simulation)
        self.assertEqual(simulation["hidden_targets"], ["#power-formula"])
        reading = context["kp"]["scenes"][2]
        self.assertEqual([cue["selector"] for cue in reading["cues"]], ["#cue1", "#cue2", "#cue3"])
        self.assertNotIn("<", json.dumps(context))

    def test_valid_script_passes_and_renders_native_actions(self):
        script = _good_script(self.specs[0])
        self.assertEqual(script_mod.validate_script(script, self.specs[0]), [])
        rendered = script_mod.render_actions(script, self.specs[0])
        self.assertEqual(rendered["intro"][0]["type"], "spotlight")
        element_ids = {item["id"] for item in self.specs[0]["plans"]["intro"]["scene"]["content"]["canvas"]["elements"]}
        self.assertIn(rendered["intro"][0]["elementId"], element_ids)
        self.assertEqual(rendered["simulation"][2], {"type": "widget_setState", "state": {"current_a": 1}})
        self.assertEqual(rendered["reading"][1], {"type": "widget_highlight", "target": "#cue2"})

    def test_rejects_verbatim_reading_student_lines_markup_and_tts_formulas(self):
        for mutate, expected in [
            (lambda s: s["scenes"]["reading"]["actions"].__setitem__(
                2, {"type": "speech", "text": CUE_TEXTS[1]}), "verbatim"),
            (lambda s: s["scenes"]["intro"]["actions"].__setitem__(
                1, {"type": "speech", "text": "Student: I think it gets hot. Why?"}), "single teacher voice"),
            (lambda s: s["scenes"]["intro"]["actions"].__setitem__(
                1, {"type": "speech", "text": "Read the passage and compare the quantities. Why?"}), "not ask the student to read"),
            (lambda s: s["scenes"]["simulation"]["actions"].__setitem__(
                7, {"type": "speech", "text": "Remember that P = I^2 R for this resistor. Why?"}), "TTS"),
            (lambda s: s["scenes"]["intro"]["actions"].__setitem__(
                1, {"type": "speech", "text": "Great job everyone. Why does it heat?"}), "praise"),
            (lambda s: s["scenes"]["intro"]["actions"].__setitem__(
                1, {"type": "speech", "text": "中文讲解为什么不发热？"}), "English"),
        ]:
            script = _good_script(self.specs[0])
            mutate(script)
            issues = script_mod.validate_script(script, self.specs[0])
            self.assertTrue(any(expected in issue for issue in issues), (expected, issues))

    def test_rejects_invalid_targets_state_and_reveal_order(self):
        script = _good_script(self.specs[0])
        script["scenes"]["simulation"]["actions"][2]["state"]["current_a"] = 9
        self.assertTrue(any("outside its range" in issue for issue in script_mod.validate_script(script, self.specs[0])))

        script = _good_script(self.specs[0])
        script["scenes"]["simulation"]["actions"][0]["target"] = "#nope"
        self.assertTrue(any("not listed" in issue for issue in script_mod.validate_script(script, self.specs[0])))

        script = _good_script(self.specs[0])
        actions = script["scenes"]["simulation"]["actions"]
        actions[5], actions[6] = actions[6], actions[5]
        issues = script_mod.validate_script(script, self.specs[0])
        self.assertTrue(any("WIDGET_REVEAL_ORDER" in issue for issue in issues), issues)

        script = _good_script(self.specs[0])
        script["scenes"]["reading"]["actions"] = [
            {"type": "speech", "text": "Look at all three parts of the page."},
            {"type": "widget_highlight", "target": "#cue1"},
            {"type": "widget_highlight", "target": "#cue2"},
            {"type": "widget_highlight", "target": "#cue3"},
            {"type": "speech", "text": "What is the answer?"},
        ]
        self.assertTrue(
            any("highlight at most 2 distinct cue selectors" in issue for issue in script_mod.validate_script(script, self.specs[0]))
        )

    def test_practice_scene_context_validation_and_apply(self):
        def practice_plan() -> dict:
            html = (
                '<!DOCTYPE html><html><body>'
                '<input id="size" type="range" min="14" max="28" step="1" value="17">'
                '<main id="reading"><p id="cue4">Worked example 1</p>'
                '<p id="cue5">Find the pressure for 20 N on 2 m2.</p></main></body></html>'
            )
            return {
                "kp_id": "topic", "role": "practice",
                "scene": {
                    "id": "scene_practice", "stageId": "stage_x", "title": "Heating",
                    "order": 4, "type": "interactive",
                    "content": {"type": "interactive", "html": html, "widgetType": "diagram", "url": ""},
                    "actions": [],
                },
                "scene_type": "interactive",
                "evidence": {"action": {
                    "type": "interactive_experiment",
                    "targets": ["#size", "#reading", "#cue4", "#cue5"],
                    "variables": [{"name": "size", "min": 14, "max": 28, "step": 1, "default": 17}],
                    "constraints": [{"id": "font", "rule": "14 <= size <= 28", "description": "Text size."}],
                }},
            }

        course, lesson = _course()
        course["plans"].append(practice_plan())
        lesson["topic"]["narrations"] = {
            "reading": [{"anchor": f"/p[{i}]", "target": f"#cue{i + 1}", "quote": text}
                        for i, text in enumerate(CUE_TEXTS)],
            "practice": [
                {"anchor": "/p[4]", "target": "#cue4", "quote": "Worked example 1"},
                {"anchor": "/p[5]", "target": "#cue5", "quote": "Find the pressure for 20 N on 2 m2."},
            ],
        }
        specs = script_mod.build_specs(course, lesson)
        self.assertEqual(specs[0]["roles"], ["intro", "simulation", "reading", "practice"])
        context = script_mod.public_context(course, specs, 0)
        self.assertEqual([scene["role"] for scene in context["kp"]["scenes"]],
                         ["intro", "simulation", "reading", "practice"])
        self.assertEqual([cue["selector"] for cue in context["kp"]["scenes"][-1]["cues"]], ["#cue4", "#cue5"])

        script = _good_script(specs[0])
        script["scenes"]["practice"] = {"actions": [
            {"type": "speech", "text": "Now try this worked example about pressure on an area."},
            {"type": "widget_highlight", "target": "#cue5"},
            {"type": "speech", "text": "The question gives a force and an area, so think about force per unit area and try the next step yourself."},
        ]}
        self.assertEqual(script_mod.validate_script(script, specs[0]), [])
        results = {"topic": {"status": "generated", "script": script, "model": script_mod.MODEL,
                             "usage": [900, 320], "target": "topic"}}
        records = script_mod.apply_scripts(course, specs, results)
        self.assertIn({"scene": "practice", "selector": "#cue5", "quote": "Find the pressure for 20 N on 2 m2."},
                      records["topic"]["source_refs"])
        self.assertEqual([action["type"] for action in specs[0]["plans"]["practice"]["scene"]["actions"]],
                         ["speech", "widget_highlight", "speech"])

        bad = copy.deepcopy(script)
        bad["scenes"]["practice"]["actions"][1] = {"type": "spotlight", "target": "#cue4"}
        self.assertTrue(any("practice only allows speech and widget_highlight" in issue
                            for issue in script_mod.validate_script(bad, specs[0])))

    def test_apply_scripts_replaces_actions_and_records_fallback(self):
        script = _good_script(self.specs[0])
        results = {"topic": {"status": "generated", "script": script, "model": script_mod.MODEL, "usage": [900, 320], "target": "topic"}}
        records = script_mod.apply_scripts(self.course, self.specs, results)
        self.assertEqual(records["topic"]["status"], "generated")
        self.assertEqual(records["topic"]["question"], script["question"])
        self.assertEqual(records["topic"]["source_refs"][0], {"scene": "reading", "selector": "#cue2", "quote": CUE_TEXTS[1]})
        self.assertTrue(any(action["type"] == "widget_highlight" for action in self.specs[0]["plans"]["reading"]["scene"]["actions"]))
        self.assertTrue(any(unit["scene"] == "reading" for unit in records["topic"]["speech_units"]))

        course, lesson = _course()
        specs = script_mod.build_specs(course, lesson)
        before = copy.deepcopy(specs[0]["plans"]["reading"]["scene"]["actions"])
        records = script_mod.apply_scripts(course, specs, {"topic": {"status": "fallback", "errors": ["invalid_output"]}})
        self.assertEqual(records["topic"]["status"], "fallback")
        self.assertEqual(specs[0]["plans"]["reading"]["scene"]["actions"], before)


class TeacherScriptGenerateTest(unittest.TestCase):
    def setUp(self):
        self.course, self.lesson = _course()
        self.specs = script_mod.build_specs(self.course, self.lesson)
        self.good = _good_script(self.specs[0])
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        patches = [
            patch.dict(os.environ, dict(LLM_MODEL=script_mod.MODEL, LLM_API_KEY="sample-key",
                                        LLM_BASE_URL="https://example.invalid")),
        ]
        for mock in patches:
            mock.start()
            self.addCleanup(mock.stop)

    def test_cache_resumes_and_never_stores_secrets(self):
        with patch.object(script_mod.httpx, "post") as post:
            post.return_value.json.return_value = _response(self.good)
            first = script_mod.generate(self.course, self.lesson, self.out)
            second = script_mod.generate(self.course, self.lesson, self.out)
        post.assert_called_once()
        self.assertEqual(first["results"]["topic"]["status"], "generated")
        self.assertEqual(second["results"]["topic"]["status"], "generated")
        self.assertEqual(first["results"]["topic"]["script"], self.good)
        self.assertFalse(any("sample-key" in path.read_text() for path in self.out.rglob("*.json")))

    def test_invalid_output_retries_with_feedback_then_succeeds(self):
        bad = _good_script(self.specs[0])
        bad["scenes"]["reading"]["actions"][2] = {"type": "speech", "text": CUE_TEXTS[1]}
        responses = [_response(bad), _response(self.good)]
        # Build responses explicitly to keep status/raise_for_status behaviour.
        class FakeResponse:
            status_code = 200
            def __init__(self, body): self._body = body
            def json(self): return self._body
            def raise_for_status(self): return None
        with patch.object(script_mod.httpx, "post") as post:
            post.side_effect = [FakeResponse(responses[0]), FakeResponse(responses[1])]
            result = script_mod.generate(self.course, self.lesson, self.out)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(result["results"]["topic"]["status"], "generated")
        second_messages = post.call_args_list[1].kwargs["json"]["messages"]
        self.assertEqual(second_messages[-2]["role"], "assistant")
        self.assertIn("rejected by the lesson validator", second_messages[-1]["content"])
        records = list((self.out / "attempts").glob("*.json"))
        self.assertEqual(len(records), 2)
        statuses = sorted(json.loads(path.read_text())["status"] for path in records)
        self.assertEqual(statuses, ["invalid", "ok"])

    def test_failed_generation_falls_back_without_raising(self):
        class FakeResponse:
            status_code = 200
            def json(self): return _response(self.good, usage=(900, script_mod.MAX_TOKENS + 1))
            def raise_for_status(self): return None
        with patch.object(script_mod.httpx, "post", return_value=FakeResponse()):
            result = script_mod.generate(self.course, self.lesson, self.out)
        self.assertEqual(result["results"]["topic"]["status"], "fallback")
        self.assertEqual(result["failed_or_reserved"], 1)
        self.assertEqual(len(list((self.out / "attempts").glob("*.json"))), script_mod.ATTEMPTS)

    def test_budget_cap_blocks_calls_and_reports_fallback(self):
        with patch.object(script_mod, "LIMIT", 0), patch.object(script_mod.httpx, "post") as post:
            result = script_mod.generate(self.course, self.lesson, self.out)
        post.assert_not_called()
        self.assertEqual(result["results"]["topic"], {"status": "fallback", "errors": ["budget_exceeded"]})

    def test_configuration_required(self):
        with patch.dict(os.environ, {"LLM_API_KEY": ""}), self.assertRaisesRegex(ValueError, "configuration"):
            script_mod.generate(self.course, self.lesson, self.out)


PAGE = """<main><section id="topic"><h2>Length</h2><p>Compare two lengths.</p>
<p>Length tells you how far apart two points are.</p></section></main>"""


class PilotTeacherScriptTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        path = "sample.html"
        (self.root / path).write_text(PAGE)
        self.db = self.root / "new-book.sqlite"
        with patch.object(book, "MANIFEST", (path,)):
            book.NewBook(self.db, self.root).sync()
        for mock in (
            patch.object(pilot, "COURSES", {"physics_heat": ("Measures", path, book._sha(PAGE), 1)}),
            patch.object(pilot, "EXCERPTS", {"physics_heat": {"topic": "Compare two lengths."}}),
            patch.object(pilot, "load_env_file"),
            patch.object(script_mod, "read_prompt", return_value="system prompt"),
            patch.dict(os.environ, dict(LLM_MODEL=script_mod.MODEL, LLM_API_KEY="sample-key",
                                        LLM_BASE_URL="https://example.invalid")),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    @patch.object(script_mod.httpx, "post")
    def test_teacher_script_build_writes_new_output_and_keeps_old_preview(self, post):
        old = self.root / "maic15" / "preview.json"
        old.parent.mkdir(parents=True)
        old.write_text("prior")

        captured = {}

        class FakeResponse:
            status_code = 200
            def __init__(self, body): self._body = body
            def json(self): return self._body
            def raise_for_status(self): return None

        def fake_post(url, **kwargs):
            messages = kwargs["json"]["messages"]
            context = json.loads(messages[1]["content"].split("\n", 1)[1])
            captured["context"] = context
            cues = [cue["selector"] for cue in context["kp"]["scenes"][-1]["cues"]]
            script = {
                "question": "How can two lengths be compared?",
                "understand": "Lengths are compared using the same unit.",
                "takeaway": "Compare lengths using a common unit.",
                "scenes": {
                    "intro": {"actions": [
                        {"type": "spotlight", "target": "title"},
                        {"type": "speech", "text": "Welcome. Today we ask how two lengths can be compared fairly?"},
                        {"type": "laser", "target": "body"},
                        {"type": "speech", "text": "Keep this starting sentence in mind while we unpack it."},
                    ]},
                    "reading": {"actions": [
                        {"type": "speech", "text": "Now look at how the page describes the comparison."},
                        {"type": "widget_highlight", "target": cues[1]},
                        {"type": "speech", "text": "A fair comparison uses the same unit for both objects, so neither number is misleading."},
                    ]},
                },
            }
            return FakeResponse(_response(script))

        post.side_effect = fake_post
        pilot.build_teacher_script(local=self.root)
        out = self.root / "maic15-script"
        preview = json.loads((out / "preview.json").read_text())
        course, = preview["courses"]
        self.assertEqual(course["course_id"], "physics_heat")
        self.assertEqual(course["teacher_script"]["topic"]["status"], "generated")
        self.assertEqual(course["teacher_script"]["topic"]["source_refs"][0]["selector"], captured["context"]["kp"]["scenes"][-1]["cues"][1]["selector"])
        reading = next(plan for plan in course["plans"] if plan["role"] == "reading")
        self.assertTrue(any(action["type"] == "widget_highlight" for action in reading["scene"]["actions"]))
        self.assertEqual(old.read_text(), "prior")
        report = json.loads((out / "preview-report.json").read_text())
        self.assertEqual(report["status"], "unreviewed")
        self.assertEqual(report["courses"]["physics_heat"]["script_fallbacks"], [])

    def test_incomplete_batch_does_not_replace_previous_preview_with_template(self):
        out = self.root / "maic15-script"
        out.mkdir()
        (out / "preview.json").write_text("prior")
        incomplete = {"results": {"another": {"status": "generated"}}}
        with patch.object(script_mod, "generate", return_value=incomplete):
            with self.assertRaisesRegex(script_mod.Blocked, "teacher_script_incomplete"):
                pilot.build_teacher_script(local=self.root)
        self.assertEqual((out / "preview.json").read_text(), "prior")
        failure, = json.loads((out / "last-failure.json").read_text())["failures"]
        self.assertEqual(failure["target"], "topic")
        self.assertTrue(failure["anchors"])

    def test_failed_generation_never_replaces_previous_output(self):
        out = self.root / "maic15-script"
        out.mkdir()
        (out / "preview.json").write_text("prior")
        with patch.object(script_mod.httpx, "post", side_effect=TimeoutError):
            with self.assertRaises(script_mod.Blocked):
                pilot.build_teacher_script(local=self.root)
        self.assertEqual((out / "preview.json").read_text(), "prior")
