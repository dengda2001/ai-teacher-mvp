import json
import unittest
from unittest.mock import Mock

from llm.teacher import LLMTeacher
from runtime.teaching.contracts import GradeResult


class TeacherDiagnosisTests(unittest.TestCase):
    def feedback(self, raw, verdict=0, submitted="144 J"):
        gateway = Mock()
        gateway.complete.return_value.text = raw
        answer = LLMTeacher(gateway).feedback({}, submitted, GradeResult(verdict))
        gateway.complete.assert_called_once()
        self.assertIsInstance(answer, str)
        return answer

    def response(self, **changes):
        diagnosis = dict(category="unknown", evidence="144 J", question="144 是怎么算的？",
                         status="confirmed")
        diagnosis.update(changes)
        return json.dumps(dict(feedback="请检查代入。", diagnosis=diagnosis))

    def test_candidate_only(self):
        for verdict in (0, 3):
            answer = self.feedback("```json\n" + self.response() + "\n```", verdict)
            self.assertEqual(answer, "请检查代入。")
            self.assertEqual(answer.diagnosis, {
                "category": "unknown", "evidence": "144 J",
                "question": "144 是怎么算的？", "status": "candidate",
            })

    def test_reject_unrelated_or_invalid_diagnosis(self):
        for verdict in (1, 2, 4, 5):
            self.assertIsNone(self.feedback(self.response(), verdict).diagnosis)
        for changes in (dict(category=[]), dict(category="other"), dict(evidence="36 J"),
                        dict(question=" "), dict(question="a" * 161)):
            answer = self.feedback(self.response(**changes))
            self.assertEqual(answer, "请检查代入。")
            self.assertIsNone(answer.diagnosis)

    def test_legacy_and_malformed(self):
        self.assertEqual(self.feedback("旧版反馈"), "旧版反馈")
        self.assertEqual(self.feedback('{"feedback":'), "")

    def test_bare_values_and_unitless_arithmetic(self):
        for submitted in ("144 J", "36", "6*6", "6x6"):
            raw = self.response(category="unit", evidence=submitted)
            answer = self.feedback(raw, submitted=submitted)
            self.assertEqual(answer.diagnosis["category"], "unknown")

    def test_json_field_labels_are_not_evidence(self):
        submitted = '{"R":"4","P":"36","W":"144"}'
        self.assertIsNone(self.feedback(self.response(evidence="W"), submitted=submitted).diagnosis)
        result = self.feedback(self.response(category="formula", evidence="144"), submitted=submitted)
        self.assertEqual(result.diagnosis["category"], "unknown")

    def test_revision_requires_current_evidence_and_streams_only_reply(self):
        for evidence, expected in [
            ("把4分钟当4秒", "unit"), ("144 J", None), ("36x4", None),
            ("忘记乘时间", None),
            ("4", None),
        ]:
            with self.subTest(evidence=evidence):
                gateway = Mock()
                gateway.complete.return_value.text = self.response(category="unit", evidence=evidence)
                chunks = []
                state = dict(last_node="grade", last_submission="144 J",
                             last_verdict={"diagnosis": {"status": "candidate", "category": "unknown"}})
                result = LLMTeacher(gateway).answer_stream(
                    "我用36x4，把4分钟当4秒", {}, {}, state, chunks.append
                )
                gateway.complete.assert_called_once()
                gateway.stream.assert_not_called()
                self.assertEqual(chunks, ["请检查代入。"])
                if expected:
                    self.assertEqual(result.diagnosis, {
                        "status": "revised", "category": expected, "evidence": evidence,
                    })
                else:
                    self.assertIsNone(result.diagnosis)

    def test_multipart_evidence_excludes_internal_keys(self):
        submitted = json.dumps({"rate": {"kind": "numeric", "values": {"x": "6*6"}}})
        for evidence in ("rate", "numeric", "values"):
            self.assertIsNone(self.feedback(self.response(evidence=evidence), submitted=submitted).diagnosis)
        self.assertEqual(self.feedback(self.response(evidence="6*6"), submitted=submitted).diagnosis["evidence"], "6*6")
