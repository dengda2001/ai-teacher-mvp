import unittest
from copy import deepcopy

from app.openmaic_quiz import BLANKS, QUESTIONS, QuizPreview, validate_answers
from scripts.openmaic_quiz import fixture


class NativeQuizTest(unittest.TestCase):
    def setUp(self):
        self.store = QuizPreview("alice", "physics", "heat", "v1")
        self.load = dict(kind="load", courseId="physics", sceneId="heat")
        self.values = ["I²Rt", " 160 ", "J", "还要考虑质量、比热容等"]
        self.blanks = [dict(blankId=b["blankId"], order=b["order"], inputType=b["inputType"], value=v)
                       for b, v in zip(BLANKS, self.values)]
        self.items = [dict(questionVersionId=q["id"], type=q["type"], answers=a)
                      for q, a in zip(QUESTIONS, [["B"], ["A", "B"], self.blanks])]
        self.event = dict(self.store.binding, kind="submit", seq=1, items=self.items)

    def test_draft_submit_replay(self):
        shared = deepcopy(fixture())
        draft = deepcopy(self.event)
        draft["kind"] = "draft"
        draft["items"][-1]["answers"][1]["value"] = ""
        saved = self.store.event("alice", draft)
        self.assertIsNone(saved["feedback"])
        self.assertEqual(self.store.event("alice", self.load), saved)
        self.event["seq"] = 2
        result = self.store.event("alice", self.event)
        self.assertTrue(result["feedback"])
        self.assertIn(" 160 ", result["answers"][QUESTIONS[-1]["id"]])
        self.assertEqual(set(result), {"binding", "seq", "answers", "feedback"})
        self.assertEqual(self.store.event("alice", self.event), result)
        self.items[0]["answers"] = ["A"]
        with self.assertRaises(ValueError):
            self.store.event("alice", self.event)
        self.assertEqual(self.store.event("alice", self.load), result)
        self.assertEqual(self.store.audit, [dict(source="quiz", kind="draft", seq=1),
                                            dict(source="quiz", kind="submit", seq=2)])
        self.assertEqual(shared, fixture())

    def test_reject_invalid_event(self):
        with self.assertRaises(PermissionError):
            self.store.event("bob", self.event)
        for change in (dict(courseId="other"), dict(sceneId="other"), dict(courseVersion="v2"),
                       dict(attemptId="other"), dict(lessonSessionId="other"), dict(kind="cue_user"),
                       dict(verdict="correct"), dict(seq=2), dict(seq=True), dict(items=self.items[:2])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.store.event("alice", self.event | change)
        for index, change in [(0, dict(questionVersionId="v2")), (0, dict(answers=["A", "B"])),
                              (1, dict(answers=["B", "A"])), (1, dict(answers=["A", "A"])),
                              (1, dict(answers=["Z"])), (2, dict(type="single"))]:
            event = deepcopy(self.event)
            event["items"][index].update(change)
            with self.assertRaises(ValueError):
                self.store.event("alice", event)
        self.assertEqual(self.store.sequence, 0)

    def test_multiblank_validation(self):
        a, b, c, d = self.blanks
        for answers in ([a, b, c], [b, a, c, d], [a, b | dict(blankId="formula"), c, d],
                        [a | dict(order=False), b, c, d], [a, b | dict(value="NaN"), c, d],
                        [a, b, c | dict(value=""), d], [a, b, c, d | dict(inputType="unit")],
                        [a | dict(unknown=True), b, c, d]):
            with self.subTest(answers=answers), self.assertRaises(ValueError):
                validate_answers(QUESTIONS[-1], BLANKS, answers)
        restricted = deepcopy(BLANKS)
        restricted[2]["units"] = ["kJ"]
        with self.assertRaises(ValueError):
            validate_answers(QUESTIONS[-1], restricted, self.blanks)

    def test_student_and_version_isolation(self):
        self.store.event("alice", self.event)
        with self.assertRaises(PermissionError):
            self.store.event("bob", self.load)
        for owner, version in (("bob", "v1"), ("alice", "v2")):
            other = QuizPreview(owner, "physics", "heat", version)
            self.assertEqual(other.event(owner, self.load)["answers"], {})
            with self.assertRaises(ValueError):
                other.event(owner, self.event)
