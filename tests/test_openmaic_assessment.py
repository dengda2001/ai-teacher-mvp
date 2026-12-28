"""MAIC-06 正式判题与提示测试（固定四级提示/类别隔离/pending_review/真实 API）。"""
from __future__ import annotations

import copy
import json
import sqlite3
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.openmaic_assessment import (
    AssessmentError,
    HINT_LEVELS,
    NON_UNLOCKING_PRESENTATION_EVENTS,
    build_submission_audit,
    classify_question_source,
    evidence_policy,
    feedback_presentation,
    mastery_policy,
    next_hint_request,
    pending_review_record,
    presentation_event_effect,
    resolve_pending_review,
)
from app.openmaic_classroom import derive_gate, map_formal_submit
from tests.test_api_bff import ApiTestBase, FakeGrader

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/openmaic_assessment"
PRACTICE_INPUT = {"kind": "numeric", "values": {"R": "5.0", "P": "36", "W": "8640"}}


def _fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class AssessmentPolicyTest(unittest.TestCase):
    def test_pending_feedback_requires_final_verdict_and_preserves_source(self):
        record = _fixture("pending-review.json")
        for stage in ("practice", "review"):
            prompt = {
                "kind": "feedback",
                "stage": stage,
                "prompt_id": "feedback_1",
                "actions": [{"id": a} for a in ("continue", "retry", "question", "submit")],
            }
            for verdict in (None, "", "needs_judge", "error", "not_graded", "unknown"):
                with self.subTest(stage=stage, verdict=verdict):
                    gate = derive_gate({"prompt": {**prompt, "verdict": verdict}})
                    self.assertTrue(gate["locked"])
                    self.assertEqual(gate["allowed_actions"], ["retry", "question"])
                    self.assertFalse(evidence_policy({**record, "verdict": verdict})["mastery_eligible"])
                    with self.assertRaises(ValueError):
                        resolve_pending_review(record, verdict=verdict, mastery={"evidence_n": 1})
            for verdict in ("correct", "incorrect", "partial"):
                self.assertFalse(derive_gate({"prompt": {**prompt, "verdict": verdict}})["locked"])
                pending = {
                    **record,
                    "source_kind": f"formal_{stage}",
                    "practice_kind": stage,
                    "help_level": "independent",
                    "hint_level": 1 if stage == "practice" else 0,
                }
                result = resolve_pending_review(
                    pending, verdict=verdict, mastery={"evidence_n": 1}, independent_evidence=True,
                )
                self.assertFalse(result["gate_locked"])
                self.assertFalse(result["independent_evidence"])
                self.assertEqual(result["mastery_eligible"], stage == "practice")
                if stage == "review":
                    self.assertIsNone(result["mastery"])
                with self.assertRaises(ValueError):
                    resolve_pending_review(result, verdict="correct")

    def test_hint_levels_question_isolation_and_presentation_events(self):
        levels = _fixture("hint-levels.json")
        self.assertEqual(levels["max_level"], max(HINT_LEVELS))
        self.assertEqual(
            {item["level"]: item["label"] for item in levels["levels"]},
            HINT_LEVELS,
        )
        self.assertEqual(
            list(HINT_LEVELS.values()),
            ["重述", "回忆", "思路辅助线", "完整解法"],
        )

        isolation = _fixture("question-isolation.json")
        for item in isolation:
            snapshot = {
                "prompt": {
                    "kind": "question",
                    "stage": item["prompt_stage"],
                    "question_id": "iv_9",
                    "actions": [{"id": "submit"}],
                }
            }
            if item["source_kind"] == "temporary":
                source = classify_question_source(snapshot, "temporary")
            else:
                source = classify_question_source(snapshot)
            self.assertEqual(source, item["source_kind"])
            policy = mastery_policy(source)
            for field in (
                "mastery_eligible",
                "counts_mastery",
                "evidence_allowed",
                "review_only",
            ):
                self.assertEqual(
                    policy[field],
                    item[field],
                    f"{item['source_kind']}.{field}",
                )
        with self.assertRaises(AssessmentError):
            mastery_policy("unknown")
        with self.assertRaises(AssessmentError):
            classify_question_source({"prompt": {"kind": "continue"}})

        for event_type in NON_UNLOCKING_PRESENTATION_EVENTS:
            effect = presentation_event_effect(event_type)
            self.assertFalse(effect["unlocks_gate"])
            self.assertFalse(effect["teaching_changed"])
            self.assertFalse(effect["creates_evidence"])
        with self.assertRaises(AssessmentError):
            presentation_event_effect("unknown_event")

    def test_evidence_policy_flags_help_retry_and_pending_review(self):
        independent = {
            "source_kind": "formal_practice",
            "practice_kind": "practice",
            "verdict": "correct",
            "hint_level": 0,
            "help_level": "independent",
            "attempt_current": 1,
            "asked": False,
            "previously_answered": False,
        }
        policy = evidence_policy(independent)
        self.assertTrue(policy["mastery_eligible"])
        self.assertTrue(policy["independent_evidence"])
        self.assertFalse(policy["requires_new_question_verification"])

        for mutation in (
            {"hint_level": 1, "help_level": "hint"},
            {"asked": True, "help_level": "question"},
            {"attempt_current": 2, "help_level": "repeat"},
            {"previously_answered": True, "help_level": "repeat"},
        ):
            record = {**independent, **mutation}
            policy = evidence_policy(record)
            self.assertFalse(policy["independent_evidence"], mutation)
            self.assertTrue(policy["requires_new_question_verification"], mutation)
            self.assertTrue(policy["help_used"], mutation)

        for source in ("formal_review", "example", "temporary"):
            record = {**independent, "source_kind": source}
            policy = evidence_policy(record)
            self.assertFalse(policy["mastery_eligible"])
            self.assertFalse(policy["independent_evidence"])

        pending = {**independent, "verdict": "needs_judge"}
        policy = evidence_policy(pending)
        self.assertFalse(policy["mastery_eligible"])
        self.assertFalse(policy["independent_evidence"])


class AssessmentApiTest(ApiTestBase):
    def _setup(self, verdict: int = 1):
        db = self.make_db(credits=2)
        grader = FakeGrader(verdict=verdict, score=1.0 if verdict == 1 else None, detail="正确" if verdict == 1 else "无法判定")
        app = self.make_app(db, grader=grader)
        client = TestClient(app)
        self.login(client)
        lesson_id = self.open_lesson(client)["lesson_id"]
        return db, grader, client, lesson_id

    def _practice_prompt(self, client: TestClient, lesson_id: str) -> dict[str, Any]:
        state, _ = self.advance_until(
            client,
            lesson_id,
            lambda prompt, _snap: prompt.get("kind") == "question"
            and prompt.get("stage") == "practice",
        )
        return state

    def _action(self, action_type: str, version: int, **extra: Any) -> dict[str, Any]:
        payload = {
            "type": action_type,
            "action_id": str(uuid.uuid4()),
            "expected_version": version,
        }
        payload.update(extra)
        return payload

    def test_four_fixed_hints_feedback_audit_and_followup_no_new_evidence(self):
        db, grader, client, lesson_id = self._setup(verdict=1)
        snapshot = self._practice_prompt(client, lesson_id)
        question_id = snapshot["prompt"]["question_id"]
        timeline_before = len(snapshot["timeline"])

        for expected_level, expected_label in (
            (1, "重述"),
            (2, "回忆"),
            (3, "思路辅助线"),
            (4, "完整解法"),
        ):
            before = snapshot
            request = next_hint_request(
                before,
                action_id=str(uuid.uuid4()),
                expected_version=before["version"],
            )
            self.assertEqual(request["level"], expected_level)
            self.assertEqual(request["label"], expected_label)
            self.assertEqual(request["help_level"], f"hint_{expected_level}")
            events = self.turn(client, lesson_id, request["action"])
            snapshot = events[-1]["snapshot"]
            prompt = snapshot["prompt"]
            self.assertEqual(prompt["kind"], "question")
            self.assertEqual(prompt["stage"], "practice")
            self.assertEqual(prompt["question_id"], question_id)
            self.assertNotEqual(prompt["prompt_id"], before["prompt"]["prompt_id"])
            self.assertEqual(prompt["hint"]["level"], expected_level)
            self.assertTrue(prompt["hint"]["text"])
            self.assertEqual(len(snapshot["timeline"]), timeline_before)
            self.assertEqual(len(grader.calls), 0)
            self.assertEqual(snapshot["version"], before["version"] + 1)

        # 第 4 级之后拒绝继续提示；不调用后端。
        state_before_block = self.state(client, lesson_id)
        with self.assertRaises(AssessmentError) as ctx:
            next_hint_request(
                snapshot,
                action_id=str(uuid.uuid4()),
                expected_version=snapshot["version"],
            )
        self.assertEqual(ctx.exception.code, "hint_limit_reached")
        self.assertEqual(self.state(client, lesson_id)["version"], state_before_block["version"])

        # 带提示提交：审计记录提示级别、标签、帮助程度与换题要求；mastery 只来自后端。
        before_submit = snapshot
        submit_action = self._action(
            "submit", snapshot["version"], input=PRACTICE_INPUT, think_s=12.5
        )
        events = self.turn(client, lesson_id, submit_action)
        after_submit = events[-1]["snapshot"]
        self.assertEqual(after_submit["prompt"]["kind"], "feedback")
        self.assertEqual(after_submit["prompt"]["verdict"], "correct")
        self.assertEqual(len(grader.calls), 1)
        audit = build_submission_audit(
            before_submit,
            after_submit,
            action_id=submit_action["action_id"],
            expected_version=submit_action["expected_version"],
            attempt_id="attempt_1",
            attempt_current=1,
            asked=False,
            previously_answered=False,
        )
        self.assertEqual(audit["source_kind"], "formal_practice")
        self.assertEqual(audit["questionVersionId"], question_id)
        self.assertEqual(audit["lesson_session_id"], lesson_id)
        self.assertEqual(audit["practice_kind"], "practice")
        self.assertEqual(audit["attemptId"], "attempt_1")
        self.assertEqual(audit["action_id"], submit_action["action_id"])
        self.assertEqual(audit["hint_level"], 4)
        self.assertEqual(audit["hint_label"], "完整解法")
        self.assertEqual(audit["help_level"], "hint")
        self.assertEqual(audit["verdict"], "correct")
        self.assertTrue(audit["mastery_eligible"])
        self.assertFalse(audit["independent_evidence"])
        self.assertTrue(audit["requires_new_question_verification"])
        self.assertFalse(audit["pending_review"])
        self.assertEqual(audit["mastery"], after_submit["prompt"]["mastery"])
        self.assertEqual(audit["version_after"], after_submit["version"])
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 1
            )

        # 反馈呈现全部来自后端；反馈后追问不产生新判题证据。
        presentation = feedback_presentation(after_submit)
        self.assertEqual(presentation["verdict"], "correct")
        self.assertEqual(presentation["question_id"], question_id)
        self.assertEqual(presentation["mastery"], after_submit["prompt"]["mastery"])
        with self.assertRaises(AssessmentError) as hint_ctx:
            next_hint_request(
                after_submit,
                action_id=str(uuid.uuid4()),
                expected_version=after_submit["version"],
            )
        self.assertEqual(hint_ctx.exception.code, "action_not_allowed")

        followup_action = self._action(
            "question", after_submit["version"], text="为什么电阻算错了？"
        )
        followup_events = self.turn(client, lesson_id, followup_action)
        after_followup = followup_events[-1]["snapshot"]
        self.assertEqual(after_followup["prompt"]["kind"], "feedback")
        self.assertEqual(after_followup["prompt"]["question_id"], question_id)
        self.assertEqual(after_followup["prompt"]["verdict"], "correct")
        self.assertEqual(
            after_followup["prompt"]["mastery"],
            after_submit["prompt"]["mastery"],
        )
        self.assertEqual(after_followup["timeline"][-1]["kind"], "followup")
        self.assertEqual(len(grader.calls), 1)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 1
            )

        # 重复提交（同一 action_id）只回放，不重复判题/写证据；attemptId 只作业务关联。
        replay = self.turn(client, lesson_id, submit_action)
        self.assertEqual(len(replay), 1)
        self.assertTrue(replay[0]["replayed"])
        self.assertEqual(replay[0]["snapshot"]["version"], after_followup["version"])
        self.assertEqual(len(grader.calls), 1)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 1
            )
        binding = {
            "tenant_id": "1",
            "student_id": "2",
            "lesson_id": lesson_id,
        }
        payload_a = {
            "prompt_id": before_submit["prompt"]["prompt_id"],
            "questionVersionId": question_id,
            "attemptId": "attempt_A",
            "kpId": before_submit["prompt"]["kp_id"],
            "lesson_session_id": lesson_id,
            "practice_kind": "practice",
            "input": PRACTICE_INPUT,
        }
        payload_b = {**payload_a, "attemptId": "attempt_B"}
        mapped_a = map_formal_submit(
            payload_a,
            {**before_submit, "prompt": {**before_submit["prompt"], "attempt_id": "attempt_A"}},
            binding,
            action_id="fixed-action-id",
        )
        mapped_b = map_formal_submit(
            payload_b,
            {**before_submit, "prompt": {**before_submit["prompt"], "attempt_id": "attempt_B"}},
            binding,
            action_id="fixed-action-id",
        )
        self.assertEqual(mapped_a["action"], mapped_b["action"])
        self.assertEqual(mapped_a["correlation"]["attemptId"], "attempt_A")
        self.assertEqual(mapped_b["correlation"]["attemptId"], "attempt_B")
        self.assertNotIn("attemptId", mapped_b["action"])

    def test_example_isolation_and_independent_practice_evidence(self):
        db, grader, client, lesson_id = self._setup(verdict=1)
        example_state, _ = self.advance_until(
            client,
            lesson_id,
            lambda prompt, _snap: prompt.get("kind") == "question"
            and prompt.get("stage") == "example",
        )
        self.assertEqual(example_state["prompt"]["input"]["kind"], "short_text")
        example_action = self._action(
            "submit", example_state["version"], input={"kind": "short_text", "text": "V=IR"}
        )
        example_events = self.turn(client, lesson_id, example_action)
        after_example = example_events[-1]["snapshot"]
        self.assertEqual(after_example["prompt"]["stage"], "practice")
        example_audit = build_submission_audit(
            example_state,
            after_example,
            action_id=example_action["action_id"],
            expected_version=example_action["expected_version"],
            attempt_id="example_attempt",
        )
        self.assertEqual(example_audit["source_kind"], "example")
        self.assertFalse(example_audit["mastery_eligible"])
        self.assertFalse(example_audit["independent_evidence"])
        self.assertIsNone(example_audit["mastery"])
        self.assertEqual(example_audit["route"], "example_to_practice")
        self.assertEqual(example_audit["timeline_entry_kind"], "example")
        self.assertEqual(example_audit["verdict"], "correct")
        self.assertEqual(len(grader.calls), 1)

        # 正式练习无提示作答：独立证据；例题不计掌握（evidence_n 从 1 开始）。
        before_practice = after_example
        self.assertIsNone(self.state(client, lesson_id)["prompt"].get("hint"))
        practice_action = self._action(
            "submit", before_practice["version"], input=PRACTICE_INPUT
        )
        practice_events = self.turn(client, lesson_id, practice_action)
        after_practice = practice_events[-1]["snapshot"]
        self.assertEqual(after_practice["prompt"]["kind"], "feedback")
        self.assertEqual(after_practice["prompt"]["stage"], "practice")
        audit = build_submission_audit(
            before_practice,
            after_practice,
            action_id=practice_action["action_id"],
            expected_version=practice_action["expected_version"],
            attempt_id="practice_attempt_1",
            attempt_current=1,
            asked=False,
            previously_answered=False,
        )
        self.assertEqual(audit["source_kind"], "formal_practice")
        self.assertEqual(audit["hint_level"], 0)
        self.assertEqual(audit["help_level"], "independent")
        self.assertTrue(audit["independent_evidence"])
        self.assertFalse(audit["requires_new_question_verification"])
        self.assertTrue(audit["mastery_eligible"])
        self.assertEqual(audit["verdict"], "correct")
        self.assertEqual(audit["mastery"]["evidence_n"], 1)
        self.assertEqual(audit["attemptId"], "practice_attempt_1")
        self.assertEqual(len(grader.calls), 2)
        with closing(sqlite3.connect(db)) as conn:
            answers_before_replay = conn.execute(
                "SELECT COUNT(*) FROM answer"
            ).fetchone()[0]
        replay = self.turn(client, lesson_id, practice_action)
        self.assertTrue(replay[0]["replayed"])
        self.assertEqual(len(grader.calls), 2)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0],
                answers_before_replay,
            )

    def test_pending_review_preserves_answer_gate_and_regrade(self):
        db, grader, client, lesson_id = self._setup(verdict=2)
        snapshot = self._practice_prompt(client, lesson_id)
        preserved_answer = copy.deepcopy(PRACTICE_INPUT)
        submit_action = self._action(
            "submit",
            snapshot["version"],
            input=preserved_answer,
        )
        events = self.turn(client, lesson_id, submit_action)
        after = events[-1]["snapshot"]
        prompt = after["prompt"]
        self.assertEqual(prompt["kind"], "feedback")
        self.assertEqual(prompt["verdict"], "needs_judge")
        self.assertEqual(prompt["mastery"]["evidence_n"], 0)
        self.assertIn("retry", [a["id"] for a in prompt["actions"]])
        gate = derive_gate(after)
        self.assertTrue(gate["locked"])
        self.assertIn("retry", gate["allowed_actions"])
        self.assertNotIn("continue", gate["allowed_actions"])
        initial_grader_calls = len(grader.calls)
        self.assertGreaterEqual(initial_grader_calls, 1)

        audit = build_submission_audit(
            snapshot,
            after,
            action_id=submit_action["action_id"],
            expected_version=submit_action["expected_version"],
            attempt_id="attempt_pending",
            attempt_current=1,
        )
        self.assertEqual(audit["verdict"], "needs_judge")
        self.assertTrue(audit["pending_review"])
        self.assertFalse(audit["mastery_eligible"])
        self.assertFalse(audit["independent_evidence"])
        self.assertEqual(audit["route"], "pending_review")
        record = pending_review_record(
            audit,
            preserved_answer=preserved_answer,
            retry_allowed="retry" in [a["id"] for a in prompt["actions"]],
            feedback_actions=[a["id"] for a in prompt["actions"]],
        )
        self.assertIsNotNone(record)
        assert record is not None
        self.assertEqual(record["status"], "pending_review")
        self.assertTrue(record["gate_locked"])
        self.assertFalse(record["unlocks_gate"])
        self.assertFalse(record["mastery_eligible"])
        self.assertFalse(record["counts_as_wrong"])
        self.assertTrue(record["retry_allowed"])
        self.assertEqual(record["preserved_answer"], preserved_answer)
        fixture = _fixture("pending-review.json")
        for field in (
            "status",
            "attemptId",
            "questionVersionId",
            "kpId",
            "lesson_session_id",
            "practice_kind",
            "source_kind",
            "gate_locked",
            "unlocks_gate",
            "mastery_eligible",
            "counts_as_wrong",
            "retry_allowed",
        ):
            self.assertIn(field, record)
            self.assertIn(field, fixture)
        with self.assertRaises(ValueError):
            resolve_pending_review(record, verdict="")
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 1)

        # 复核/重判：仍由后端产生 verdict/mastery；不新增 answer、不重复初判。
        self.assertEqual(after["regrades"][0]["status"], "pending")
        submission_id = after["regrades"][0]["submission_id"]
        grader.verdict, grader.score, grader.detail = 1, 1.0, "正确"
        response = client.post(
            f"/api/lessons/{lesson_id}/regrade",
            json={"submission_id": submission_id},
        )
        self.assertEqual(response.status_code, 200, response.text)
        resolved_snapshot = response.json()
        self.assertEqual(resolved_snapshot["regrades"][0]["status"], "graded")
        self.assertEqual(resolved_snapshot["prompt"]["verdict"], "correct")
        self.assertFalse(derive_gate(resolved_snapshot)["locked"])
        self.assertEqual(resolved_snapshot["prompt"]["mastery"]["evidence_n"], 1)
        resolved = resolve_pending_review(
            record,
            verdict=resolved_snapshot["prompt"]["verdict"],
            detail=resolved_snapshot["prompt"].get("detail"),
            mastery=resolved_snapshot["prompt"]["mastery"],
            independent_evidence=False,
        )
        self.assertEqual(resolved["status"], "graded")
        self.assertTrue(resolved["resolved"])
        self.assertEqual(resolved["resolved_verdict"], "correct")
        self.assertFalse(resolved["gate_locked"])
        self.assertEqual(len(grader.calls), initial_grader_calls + 1)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
