import unittest

from app.openmaic_classroom import ClassroomController
from app.openmaic_cue import cue_for
from app.openmaic_scenes import generate_scene_plans
from scripts.openmaic_focus import experiment
from scripts.openmaic_preview import course_input


class CueTest(unittest.TestCase):
    def setUp(self):
        kp = course_input("physics_heat")
        experiment(kp)
        self.plans = generate_scene_plans(kp)["plans"]
        self.plan = self.plans[1]
        self.plan["cue_user"] = dict(action_index=7, anchorId="#reference-line", promptVersion="v1",
                                     options=["Double", "Unsure"], freeResponse=True, prompt="Predict")
        self.binding = dict(tenant_id="1", student_id="2", lesson_id="lesson", course_id="physics",
                            course_version=1, plan_version_id=1)
        self.snapshot = dict(lesson_id="lesson", version=1, server_time_ms=1000)
        self.room = ClassroomController(self.binding, self.plans, snapshot=self.snapshot)
        self.cue = cue_for(self.binding, self.plan)
        self.cursor = dict(scene_id=self.cue["sceneId"], action_index=7)

    def send(self, kind="interaction.cue_user", **values):
        body = dict(self.cursor)
        if kind == "interaction.cue_user":
            body.update(self.cue, source="quick", text="Double")
        body.update(values)
        event = self.room.make_event(kind, body, plan=self.plan, binding_overrides={"action_index": 7})
        return self.room.handle_event(event)

    def test_draft_replay_and_conflicts(self):
        self.assertEqual(self.send()["code"], "bridge_out_of_order")
        self.assertEqual(self.send("playback.breakpoint_saved")["decision"], "accept")
        for field in ("anchorId", "lessonSessionId", "sceneId", "interactionId", "promptVersion"):
            self.assertEqual(self.send(**{field: "other"})["code"], "bridge_version_mismatch")
        for field in ("student_id", "course_id", "course_version"):
            other = cue_for({**self.binding, field: "other"}, self.plan)
            self.assertEqual(self.send(interactionId=other["interactionId"])["code"], "bridge_version_mismatch")
        self.assertEqual(self.send(text="Unknown")["code"], "bridge_invalid_response")
        self.assertEqual(self.send(source="draft", text="  more  ")["decision"], "accept")
        self.room = ClassroomController(self.binding, self.plans, snapshot=self.snapshot, state=self.room.export_state())
        self.assertFalse(self.send()["teaching_changed"])
        self.assertTrue(self.send()["duplicate"])
        self.assertEqual(self.send(source="free")["code"], "bridge_interaction_conflict")
        self.assertEqual(self.room.state["cues"][self.cue["interactionId"]]["draft"], "  more  ")
        self.assertFalse(self.room.state["pending_formal"])

    def test_free_response_and_locked_gate(self):
        self.send("playback.breakpoint_saved")
        self.assertEqual(self.send(source="free", text="  twice?  ")["decision"], "accept")
        self.assertEqual(self.room.state["cues"][self.cue["interactionId"]]["text"], "  twice?  ")
        self.room.apply_snapshot(dict(self.snapshot, version=2, prompt=dict(kind="question", stage="practice",
                                                                            prompt_id="required")))
        self.assertEqual(self.send()["code"], "bridge_gate_required")
