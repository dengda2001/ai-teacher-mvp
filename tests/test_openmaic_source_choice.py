from copy import deepcopy
import unittest

from app.openmaic_classroom import ClassroomController
from app.openmaic_rehearsal_lines import edit_lines
from app.openmaic_source_choice import with_prediction
from app.openmaic_scenes import generate_scene_plans
from scripts.openmaic_focus import experiment
from scripts.openmaic_preview import course_input


class SourceChoiceTest(unittest.TestCase):
    def setUp(self):
        self.spec = dict(mode="drawing", source_refs=["e"],
                         objects=[dict(id="answer", type="formula", text="P = s + 2r")],
                         steps=[dict(actions=[], speech_index=i, phase="explain") for i in range(4)])
        self.spec["steps"][-1]["actions"] = [dict(type="show", target="answer")]
        line = ("最容易错的是周长：扇形的周长要把弧长和两条半径都加上，不能只写弧长。"
                "另外，换用弧度表示圆心角时，公式里的 θ 必须用弧度值。")
        self.context = dict(language="zh", source_quotes=[dict(selector="e", text="Sector perimeter = s + 2r,")],
                            teacher_script=[dict(text=text, source_ref="e") for text in ["一", "二", "三", line]])

    def test_heat_edits_preserve_source_order_and_experiment_prediction(self):
        lines = [
            "那电线为什么不烫？因为能量转化成热的多少由功率决定。电阻R表示导体对电流的阻碍，同一个工作状态下R等于V除以I，单位是欧姆。",
            "功率是能量转移的快慢，一瓦就是一秒转移一焦耳。对电阻，把V等于IR代入P等于VI，就得到P等于I平方乘R。",
            "所以通电时间t后，转化的能量W等于Pt，也就是I平方乘R乘t。注意各量用安、欧、秒，能量才是焦；电阻要取工作温度下的值。",
        ]
        refs = ["q5", "q7", "q8"]
        script = [dict(text="保留原句")] * 3 + [
            dict(text=text, source_ref=ref) for text, ref in zip(lines, refs)
        ]
        edited, audit = edit_lines(dict(teacher_script=script))
        self.assertEqual([row["original_index"] for row in audit], [3, 4, 5])
        result = edited["teacher_script"][3:]
        self.assertEqual([unit["source_ref"] for unit in result], refs)
        for unit, terms in zip(result, [
            ("串联", "电压除以电流", "欧姆"),
            ("每秒", "一瓦", "阻值不变", "平方"),
            ("同样长", "散热", "热容量", "工作温度", "安培", "欧姆", "秒", "焦耳"),
        ]):
            for term in terms:
                self.assertIn(term, unit["text"])
            self.assertNotIn("四倍", unit["text"])
        self.assertEqual([unit["text"] for unit in script[3:]], lines)

    def test_exact_edit_and_verified_formula_before_reveal(self):
        original = deepcopy(self.context)
        edited, revisions = edit_lines(self.context)
        self.assertEqual(len(revisions), 1)
        self.assertTrue(edited["teacher_script"][-1]["text"].startswith("沿扇形"))
        spec, script, cue = with_prediction(self.spec, edited)
        self.assertEqual(cue["action_index"], 7)
        self.assertIn("沿扇形的边界", cue["prompt"])
        self.assertNotIn("2r", cue["prompt"])
        self.assertEqual(spec["steps"][3]["actions"], [])
        self.assertEqual(spec["steps"][4]["phase"], "reveal")
        self.assertEqual(script["teacher_script"][3]["text"], cue["prompt"])
        self.assertEqual(self.context, original)
        self.context["teacher_script"][-1]["text"] += " "
        self.assertFalse(edit_lines(self.context)[1])
        edited["source_quotes"][0]["text"] = "Sector perimeter = s + r"
        self.assertIsNone(with_prediction(self.spec, edited)[2])

    def test_feedback_requires_confirmation_then_explicit_resume(self):
        kp = course_input("physics_heat")
        experiment(kp)
        plans = generate_scene_plans(kp)["plans"]
        plan = plans[1]
        _, _, cue = with_prediction(self.spec, self.context)
        plan["cue_user"] = dict(cue, anchorId="#reference-line")
        binding = dict(tenant_id="1", student_id="2", lesson_id="lesson", course_id="other",
                       course_version=1, plan_version_id=1, assignment_revision="assigned")
        snap = dict(lesson_id="lesson", version=1, server_time_ms=1000)
        cursor = dict(scene_id=plan["scene"]["id"], action_index=7)
        for option, fragment in zip(cue["options"], ["只算", "另一段", "对了", "重复"]):
            room = ClassroomController(binding, plans, snapshot=snap)

            def send(source, accepted=True, **data):
                payload = dict(cursor, **data)
                if source:
                    payload["source"] = source
                if wait := room.state["waitState"]:
                    payload.update(resumeToken=wait["resumeToken"])
                kind = "interaction.branch" if source else "playback.breakpoint_saved"
                result = room.handle_event(room.make_event(kind, payload, plan=plan,
                                                           binding_overrides={"action_index": 7}))
                self.assertEqual(result["accepted"], accepted, result)

            send(None)
            send("wait")
            self.assertNotIn("correctOption", room.state["branch"])
            send("skip", False)
            send("quick", False, text="C")
            send("quick", text=option)
            room = ClassroomController(binding, plans, snapshot=snap, state=room.export_state())
            send("refresh")
            self.assertEqual(room.state["waitState"]["waitReason"], "pause")
            self.assertIn(fragment, room.state["branch"]["feedback"])
            send("resume")
            self.assertIsNone(room.state["waitState"])
            self.assertFalse(room.state["pending_formal"])


class StructuredPredictionTest(unittest.TestCase):
    """Synthetic cross-subject contracts only. These are not textbook acceptance samples."""

    def fixture(self, subject):
        from tests.test_openmaic_svg import fixture

        if subject == "geography":
            prompt, correct = "面对北方，右手指向哪里？", "A"
            options = dict(A="东", B="南", C="西", D="北")
            feedback = dict(A="面向北时，右手正指向东方。", B="南方在你身后。", C="西方在你的左手边。", D="北方在正前方。")
        else:
            prompt, correct = "请选择 go 的过去式。", "D"
            options = dict(A="goes", B="going", C="gone", D="went")
            feedback = dict(A="goes 用于第三人称单数现在时。", B="going 是现在分词。", C="gone 是过去分词。", D="went 是不规则过去式。")
        course, spec, context = fixture(subject, subject, feedback[correct],
            ["观察图中的提示。", feedback[correct]], [
                dict(id="hint", type="line", x1=100, y1=120, x2=280, y2=120),
                dict(id="answer", type="text", x=120, y=200, text=options[correct]),
            ], [[dict(type="draw", target="hint")], [dict(type="show", target="answer")]])
        context["source_page"] = subject + ".html"
        ref = spec["source_refs"][0]
        for unit in context["teacher_script"]:
            unit["source_ref"] = ref
        question = dict(schema="source-choice-v1", candidate_version="a" * 64,
                        source_page=context["source_page"], source_sha=context["source_sha"],
                        kp_id=subject, source_ref=ref, reveal_index=1, reveal_target="answer",
                        prompt=prompt, options=options, correct=correct, feedback=feedback)
        return course["plans"][0], spec, context, question

    def test_two_subjects_use_private_dynamic_keys(self):
        from app.openmaic_source_choice import public_plans, structured_prediction
        from app.openmaic_svg import build_plan

        for subject in ("geography", "english"):
            intro, spec, context, q = self.fixture(subject)
            rendered, script, cue, key = structured_prediction(spec, context, "a" * 64, q)
            plan = build_plan(intro, rendered, script)
            plan.update(segment_id="prediction", scene_version=1)
            index = cue["action_index"]
            self.assertEqual(plan["scene"]["actions"][index]["text"], q["prompt"])
            self.assertEqual(rendered["steps"][1]["actions"], [])
            self.assertEqual(rendered["steps"][2]["phase"], "reveal")
            cue["anchorId"] = plan["scene"]["actions"][index - 1]["target"]
            plan.update(cue_user=cue, prediction_key=key)
            self.assertNotIn("prediction_key", public_plans([plan])[0])
            self.assertNotIn("correct", cue)
            self.assertNotIn("feedback", cue)
            binding = dict(tenant_id="1", student_id="2", lesson_id="lesson", course_id=subject,
                           course_version=1, plan_version_id=1, assignment_revision="assigned")
            snap = dict(lesson_id="lesson", version=1, server_time_ms=1000)
            room = ClassroomController(binding, [plan], snapshot=snap)
            for source in (None, "wait", "quick"):
                payload = dict(scene_id=plan["scene"]["id"], action_index=index)
                if source:
                    payload["source"] = source
                if source == "quick":
                    payload.update(resumeToken=room.state["waitState"]["resumeToken"], text=cue["options"][1])
                kind = "interaction.branch" if source else "playback.breakpoint_saved"
                result = room.handle_event(room.make_event(kind, payload, plan=plan,
                                                           binding_overrides={"action_index": index}))
                self.assertTrue(result["accepted"], result)
            self.assertEqual(room.state["branch"]["correctOption"], q["correct"])
            self.assertEqual(room.state["branch"]["feedback"], q["feedback"]["B"])
            self.assertFalse(room.state["pending_formal"])

    def test_incomplete_or_misbound_rejected(self):
        from app.openmaic_source_choice import structured_prediction

        _, spec, context, q = self.fixture("geography")
        for field in q:
            incomplete = dict(q)
            del incomplete[field]
            with self.assertRaises(ValueError, msg=field):
                structured_prediction(spec, context, "a" * 64, incomplete)
        for field, invalid in (("source_sha", "0" * 64), ("candidate_version", "b" * 64),
                               ("source_ref", "#other"), ("source_page", "other.html"),
                               ("kp_id", "english"), ("reveal_index", True), ("reveal_index", 0),
                               ("reveal_target", "hint"), ("correct", "E"), ("options", {}),
                               ("feedback", dict.fromkeys("ABCD", "错")), ("feedback", dict(q["feedback"], D=""))):
            with self.assertRaises(ValueError, msg=field):
                structured_prediction(spec, context, "a" * 64, dict(q, **{field: invalid}))
