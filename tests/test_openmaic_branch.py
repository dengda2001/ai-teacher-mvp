import unittest

from app.openmaic_classroom import ClassroomController
from app.openmaic_scenes import generate_scene_plans
from scripts.openmaic_focus import experiment
from scripts.openmaic_preview import course_input


class BranchTest(unittest.TestCase):
    def setUp(self):
        kp = course_input("physics_heat")
        experiment(kp)
        self.plans = generate_scene_plans(kp)["plans"]
        self.plan = self.plans[1]
        self.plan["cue_user"] = dict(action_index=7, anchorId="#reference-line", promptVersion="heat-4ohm-v2",
                                     options=["Compare", "Keep time fixed"], freeResponse=True, prompt="Predict")
        self.binding = dict(tenant_id="1", student_id="2", lesson_id="lesson", course_id="physics_heat",
                            course_version=1, plan_version_id=1, assignment_revision="assigned")
        self.snapshot = dict(lesson_id="lesson", version=1, server_time_ms=1000)
        self.room = ClassroomController(self.binding, self.plans, snapshot=self.snapshot)
        self.cursor = dict(scene_id=self.plan["scene"]["id"], action_index=7)
        self.assertTrue(self.room.handle_event(self.room.make_event(
            "playback.breakpoint_saved", self.cursor, plan=self.plan, binding_overrides={"action_index": 7}
        ))["accepted"])

    def event(self, source, **data):
        payload = dict(self.cursor, source=source)
        if wait := self.room.state["waitState"]:
            payload.update(resumeToken=wait["resumeToken"])
        payload.update(data)
        return self.room.make_event("interaction.branch", payload, plan=self.plan, binding_overrides={"action_index": 7})

    def send(self, source, **data):
        outcome = self.room.handle_event(self.event(source, **data))
        self.assertTrue(outcome["accepted"], outcome)
        self.assertFalse(outcome["teaching_changed"])
        return self.room.state["branch"]

    def test_real_input_and_measurements(self):
        self.send("wait")
        wait = self.room.state["waitState"]
        for source, text in [("quick", "Compare"), ("free", "I don't know"), ("timeout", "")]:
            self.assertFalse(self.send(source, text=text)["showComparison"])
            self.assertEqual(self.room.state["waitState"], wait)
        self.assertFalse(self.room.handle_event(self.event("slider", current_a=1.5))["accepted"])
        self.assertEqual(self.send("free", text="twice")["highlight"], "#volts")
        self.assertEqual(self.room.state["waitState"]["waitReason"], "slider")
        for value in [0, 1.2, True, "2", 3]:
            self.assertFalse(self.room.handle_event(self.event("slider", current_a=value))["accepted"])
        reply = self.send("slider", current_a=1.5)["text"]
        for fact in ("1.5 A", "9 W", "90 J", "2.25"):
            self.assertIn(fact, reply)
        self.assertNotIn("2 A", reply)
        self.assertIsNone(self.room.state["waitState"])
        self.assertIn("160 J", self.send("slider", current_a=2)["text"])
        self.assertFalse(self.room.state["pending_formal"])

    def test_readings_questions_and_ambiguous_text_do_not_unlock(self):
        self.send("wait")
        for text in ("2 A", "4 Ω", "Is it twice?", "Is it twice", "四倍吗", "twice or four times", "not twice"):
            self.assertFalse(self.send("free", text=text)["showComparison"], text)
            self.assertEqual(self.room.state["waitState"]["waitReason"], "prediction")
        self.assertTrue(self.send("free", text="At 2 A I predict four times the heat at 4 Ω")["showComparison"])

    def test_four_and_guess(self):
        self.send("wait")
        reply = self.send("free", text="four times")["text"]
        self.assertIn("fixed", reply)
        self.assertIn("halves", reply)
        self.assertNotIn("guess", reply)
        self.send("skip")
        self.assertIsNone(self.room.state["waitState"])

    def test_guess_and_two_interruptions(self):
        self.send("wait")
        self.assertIn("guess", self.send("free", text="I guess 4x")["text"])
        self.send("slider", current_a=1.5)
        self.send("pause")
        pause = self.room.state["waitState"]
        for _ in range(2):
            self.assertIn("metal", self.send("interrupt", text="Can resistance change?")["text"])
            self.assertFalse(self.room.handle_event(self.event("interrupt", text="Again"))["accepted"])
            self.room = ClassroomController(self.binding, self.plans, snapshot=self.snapshot, state=self.room.export_state())
            self.assertEqual(self.send("resume")["current_a"], 1.5)
            self.assertEqual(self.room.state["waitState"], pause)
        self.send("resume")
        self.assertIsNone(self.room.state["waitState"])

    def test_reconnect_expiration_and_order(self):
        self.send("wait")
        wait = self.room.state["waitState"]
        event = self.event("draft", text="my draft")
        self.assertTrue(self.room.handle_event(event)["accepted"])
        self.assertTrue(self.room.handle_event(event)["duplicate"])
        gap = self.event("skip")
        gap["classroom_seq"] += 1
        self.assertEqual(self.room.handle_event(gap)["code"], "bridge_out_of_order")
        self.send("disconnect")
        self.assertFalse(self.room.handle_event(self.event("free", text="twice"))["accepted"])
        self.room = ClassroomController(self.binding, self.plans, snapshot=self.snapshot, state=self.room.export_state())
        self.send("refresh")
        self.send("reconnect")
        self.assertEqual(self.room.state["waitState"], wait)
        self.room.apply_snapshot(dict(self.snapshot, server_time_ms=wait["expiresAt"]))
        self.assertEqual(self.room.handle_event(self.event("skip"))["code"], "bridge_token_expired")
        self.assertEqual(self.send("reconnect")["draft"], "my draft")
        self.assertNotEqual(self.room.state["waitState"]["resumeToken"], wait["resumeToken"])
        self.assertFalse(self.room.handle_event(self.event("skip", resumeToken=wait["resumeToken"]))["accepted"])
        self.send("skip")
        self.assertFalse(self.room.state["branch"]["showComparison"])

    def test_identity_gate_and_stale_playback(self):
        event = self.event("wait")
        event["actor"]["role"] = "teacher"
        self.assertFalse(self.room.handle_event(event)["accepted"])
        self.send("wait")
        for key in ("student_id", "course_id", "course_version", "lesson_id", "assignment_revision"):
            other = ClassroomController({**self.binding, key: "other"}, self.plans,
                                        snapshot={**self.snapshot, "lesson_id": "other" if key == "lesson_id" else "lesson"},
                                        state=self.room.export_state())
            self.assertIsNone(other.state["waitState"])
        for kind in ("voice.audio_ended", "playback.action_executed", "page.switch_requested", "replay.requested"):
            self.assertFalse(self.room.handle_event(self.room.make_event(kind, {}, plan=self.plan))["accepted"])
        self.room.apply_snapshot(dict(self.snapshot, version=2, prompt=dict(kind="question", stage="practice",
                                                                            prompt_id="required")))
        self.assertEqual(self.room.handle_event(self.event("skip"))["code"], "bridge_gate_required")
        self.assertTrue(self.room.state["gate"]["locked"])

    def test_board_prediction_waits_for_real_choice_and_slider(self):
        from app.openmaic_branch import BOARD_VERSION, CHOICES

        replies = set()
        for option in CHOICES:
            with self.subTest(option=option):
                self.setUp()
                plan = self.room.plan_by_scene[self.cursor["scene_id"]]
                plan["cue_user"].update(promptVersion=BOARD_VERSION, options=list(CHOICES))
                self.assertNotIn("correctOption", self.send("wait"))
                wait = self.room.state["waitState"]
                self.assertEqual(wait["expectedInput"], "quick")
                self.assertFalse(self.room.handle_event(self.event("free", text="twice"))["accepted"])
                self.assertFalse(self.room.handle_event(self.event("quick", text="Compare"))["accepted"])
                self.assertEqual(self.room.state["waitState"], wait)
                branch = self.send("quick", text=option)
                self.assertEqual(branch["prediction"], option)
                self.assertEqual(branch["correctOption"], "C")
                self.assertNotIn("160 J", branch["text"])
                replies.add(branch["text"])
                self.assertEqual(self.room.state["waitState"]["waitReason"], "slider")
                self.assertFalse(self.room.handle_event(self.event("quick", text=option))["accepted"])
                self.assertFalse(branch["completed"])
                self.assertNotIn("160 J", self.send("slider", current_a=1.5)["text"])
                self.assertIn("160 J", self.send("slider", current_a=2)["text"])
                self.assertFalse(self.room.state["pending_formal"])
        self.assertEqual(len(replies), 4)

    def test_board_no_answer_before_prediction(self):
        from scripts.openmaic_board_assignment import BOARD_ID, heat_board
        from app.openmaic_scenes import validate_scene_plan

        kp = course_input("physics_heat")
        original = [s["segment_id"] for s in kp["segments"]]
        heat_board(kp)
        plans = generate_scene_plans(kp)["plans"]
        self.assertEqual([p["segment_id"] for p in plans], [original[0], BOARD_ID, original[1]])
        board = plans[1]
        self.assertEqual(validate_scene_plan(board), [])
        scene = board["scene"]
        self.assertEqual([a["target"] for a in scene["actions"] if a["type"] == "widget_reveal"],
                         ["#line-power", "#line-ohm", "#line-sub", "#line-note"])
        script = " ".join(a.get("text", "") for a in scene["actions"])
        self.assertNotRegex(script.lower(), r"four times|by four|160 j|4 times|quadruple")
        self.assertNotIn("I²R", scene["title"])
        self.assertNotIn('id="line-options"', scene["content"]["html"])
        self.assertNotIn('id="line-question"', scene["content"]["html"])

    def test_only_the_isolated_gateway_maps_board_to_original_anchor(self):
        from api.openmaic import Gateway
        from scripts.openmaic_board_assignment import heat_board
        from scripts.openmaic_local import RehearsalGateway

        kp = course_input("physics_heat")
        original = Gateway.source_segments(kp)
        heat_board(kp)
        self.assertEqual(RehearsalGateway.source_segments(kp), original)
        self.assertEqual(len(Gateway.source_segments(kp)), 3)
        kp["segments"][1]["sourceRefs"] = []
        self.assertEqual(len(RehearsalGateway.source_segments(kp)), 3)
