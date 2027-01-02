"""Two isolated visual-plan fixtures, also consumed by the browser rehearsal."""
from copy import deepcopy
import json
import re
import unittest
from unittest.mock import patch

from app import openmaic_svg as svg
from app import openmaic_visual_plan as visual
from app.openmaic_new_book import _sha


def fixture(kp, title, quote, speech, objects, steps):
    intro = dict(role="intro", kp_id=kp, scene=dict(title=title, stageId="stage_" + kp))
    script = dict(status="generated", source_refs=[dict(selector="#" + kp, quote=quote)],
                  speech_units=[dict(text=t) for t in speech])
    course = dict(source=dict(sha256=_sha(quote)), plans=[intro], teacher_script={kp: script})
    spec = dict(schema=visual.SCHEMA, kp_id=kp, mode="drawing", reason=title,
                source_refs=["#" + kp], objects=[dict(role="given", **obj) for obj in objects],
                steps=[dict(speech_index=i, phase="explain", actions=actions)
                       for i, actions in enumerate(steps)])
    return course, spec, visual.build_context(course, kp)


def maths():
    return fixture("sector", "扇形的边界", "扇形的边界由两条半径和一段圆弧组成。",
                   ["从圆心出发，沿半径向右。", "沿圆弧走，再回到圆心。"], [
        dict(id="radius", type="line", x1=320, y1=300, x2=570, y2=300),
        dict(id="rim", type="arc", cx=320, cy=300, r=250, start=0, end=90),
        dict(id="guide", type="polyline", points=[[320, 550], [320, 300], [570, 300]]),
        dict(id="label", type="text", x=620, y=420, text="圆弧"),
    ], [
        [dict(type="draw", target="radius")],
        [dict(type="draw", target="rim"), dict(type="draw", target="guide"),
         dict(type="erase", target="radius"), dict(type="show", target="label"),
         dict(type="highlight", target="rim")],
    ])


def physics():
    return fixture("pulse", "振幅变化", "增大振幅时，波峰上升，平衡位置保持不变。",
                   ["观察平衡位置和波峰。", "振幅增大，波峰上移。"], [
        dict(id="wave", type="function", x=100, y=100, width=800, height=400, kind="sine", a=0.4),
        dict(id="peak", type="point", cx=700, cy=220),
        dict(id="band", type="rect", x=100, y=290, width=800, height=20),
        dict(id="pointer", type="arrow", x1=700, y1=290, x2=700, y2=150),
        dict(id="label", type="formula", x=110, y=100, text="y = A sin θ"),
    ], [
        [dict(type="draw", target="wave"), dict(type="show", target="peak"),
         dict(type="show", target="band"), dict(type="fill", target="band")],
        [dict(type="parameter", target="wave", a=0.8), dict(type="move", target="peak", dx=0, dy=-80),
         dict(type="draw", target="pointer"), dict(type="show", target="label")],
    ])


def comparison():
    course, spec, context = fixture(
        "seasons", "昼夜对照", "春分前后昼夜时长接近。",
        ["先比较两栏，分别表示白天和夜晚。", "看夜晚这一侧，春分前后两者接近。"],
        [dict(id="day", type="text", x=150, y=180, text="白天"),
         dict(id="night", type="text", x=550, y=180, text="夜晚"),
         dict(id="finding", type="text", x=300, y=380, text="时长接近")],
        [[dict(type="show", target="day"), dict(type="show", target="night")],
         [dict(type="highlight", target="night"), dict(type="show", target="finding")]])
    spec["mode"] = "highlight"
    return course, spec, context


def previews():
    return [svg.preview(*factory())["plan"] for factory in (maths, physics, comparison)]


class SVGTest(unittest.TestCase):
    def test_prepaint_only_opening_facts(self):
        _, spec, _ = comparison()
        self.assertEqual(svg._opening_targets(spec), ["day", "night"])
        spec["objects"][1]["role"] = "answer"
        self.assertEqual(svg._opening_targets(spec), ["day"])
        spec["steps"][0]["phase"] = "predict"
        self.assertEqual(svg._opening_targets(spec), [])
        self.assertEqual(svg._opening_targets(maths()[1]), [])

    def test_native_plans(self):
        for factory in (maths, physics):
            args = factory()
            original = deepcopy(args)
            plan = svg.preview(*args)["plan"]
            self.assertEqual(args, original)
            self.assertEqual(plan, svg.preview(*args)["plan"])
            self.assertEqual(plan["scene"]["type"], "interactive")
            self.assertEqual(plan["board"]["source_refs"], args[1]["source_refs"])
            actions = plan["scene"]["actions"]
            self.assertEqual([a["text"] for a in actions[1::2]], [s["text"] for s in args[2]["teacher_script"]])
            self.assertEqual([a["target"] for a in actions[::2]], plan["evidence"]["action"]["targets"][1:])
            self.assertNotIn("__PLAN_JSON__", plan["scene"]["content"]["html"])

    def test_reject_untrusted_geometry_actions_and_resources(self):
        for item, changes in [
            ("curve", dict(kind="eval")), ("curve", dict(a=True)), ("curve", dict(href="https://bad")),
            ("curve", dict(onload="alert(1)")), ("curve", dict(type="path")), ("curve", dict(width=901)),
            ("parameter", dict(a=float("inf"))), ("parameter", dict(target="peak")),
            ("move", dict(dx=301)), ("move", dict(dy=-221)), ("move", dict(type="transmute")),
            ("move", dict(style="url(x)")), ("fill", dict(target="wave")),
        ]:
            course, spec, context = physics()
            first, second = spec["steps"]
            fields = dict(curve=spec["objects"][0], parameter=second["actions"][0],
                          move=second["actions"][1], fill=first["actions"][3])
            fields[item].update(changes)
            self.assertEqual(svg.preview(course, spec, context)["fallback"], "retain_original", changes)

    def test_binding_and_template_failure(self):
        course, spec, context = maths()
        first = svg.preview(course, spec, context)["plan"]["board"]
        course["source"]["sha256"] = "b" * 64
        self.assertEqual(svg.preview(course, spec, context)["errors"], ["context_mismatch"])
        updated = visual.build_context(course, "sector")
        second = svg.preview(course, spec, updated)["plan"]["board"]
        self.assertNotEqual(first["planVersion"], second["planVersion"])
        with patch.object(svg, "TEMPLATE") as template:
            template.read_text.return_value = "truncated"
            self.assertEqual(svg.preview(course, spec, updated)["errors"], ["template_contract"])

    def test_caption_timeline_and_plan_payload_match_teacher_script(self):
        self.assertEqual(svg._reading_ms(""), 2000)
        self.assertEqual(svg._reading_ms("一" * 20), 3000)
        self.assertEqual(svg._reading_ms("word " * 14 + "word"), 3600)
        self.assertEqual(svg._reading_ms("电流 current"), 2000)
        for factory in (maths, physics):
            course, spec, context = factory()
            plan = svg.preview(course, spec, context)["plan"]
            captions = [unit["text"] for unit in context["teacher_script"]]
            timeline = plan["board"]["timeline"]
            self.assertEqual(timeline, [dict(speech_index=i, duration_ms=svg._reading_ms(text))
                                        for i, text in enumerate(captions)])
            self.assertRegex(plan["board"]["planVersion"], "^[0-9a-f]{64}$")
            html = plan["scene"]["content"]["html"]
            payload = json.loads(re.search(r'<script type="application/json" id="plan">(.*?)</script>',
                                           html, re.S)[1])
            self.assertEqual(payload["captions"], captions)
            self.assertEqual(payload["timeline"], timeline)
            self.assertEqual(payload["planVersion"], plan["board"]["planVersion"])
            self.assertEqual(payload["interactionId"], plan["board"]["interactionId"])
