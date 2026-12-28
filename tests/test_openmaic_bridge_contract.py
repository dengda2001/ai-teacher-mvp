"""MAIC-02 教学桥接契约测试。

两层验证：
1. 契约 fixture 的信封结构、拒绝矩阵与正式提交字段映射（不依赖网络/数据库）；
2. 现有 Python `/api/lessons`、`/turn`、`/state` 的权威语义：版本、动作 gate、
   幂等回放、状态重建、跨身份隔离与不重复写证据（临时 SQLite + Fake 组件）。
"""
from __future__ import annotations

import copy
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from tests.test_api_bff import ApiTestBase, FakeGrader

FIXTURES_DIR = (
    Path(__file__).resolve().parent.parent
    / "docs"
    / "openmaic-bridge-contract"
    / "fixtures"
)
SCHEMA_VERSION = "openmaic-bridge/1"

COMMAND_TYPES = {
    "classroom.sync_snapshot",
    "classroom.play_segment",
    "classroom.restore_breakpoint",
    "classroom.set_required_gate",
    "classroom.revoke_binding",
    "classroom.present_native_error",
}
EVENT_TYPES = {
    "playback.position_changed",
    "playback.breakpoint_saved",
    "playback.action_executed",
    "interaction.widget_changed",
    "question.bypass_asked",
    "question.help_requested",
    "whiteboard.updated",
    "voice.position",
    "voice.audio_ended",
    "replay.requested",
    "page.switch_requested",
    "gate.submitted",
    "formal.answer_submitted",
    "classroom.error",
}
REQUIRED_TOP = (
    "schema_version",
    "message_kind",
    "message_id",
    "type",
    "source",
    "target",
    "actor",
    "correlation_id",
    "occurred_at_ms",
    "binding",
    "payload",
)
REQUIRED_ACTOR = ("tenant_id", "student_id", "role")
REQUIRED_BINDING = (
    "tenant_id",
    "student_id",
    "lesson_id",
    "lesson_session_version",
    "plan_version_id",
    "kp_id",
    "segment_id",
    "course_id",
    "course_version",
    "scene_id",
    "scene_version",
    "action_index",
)
FORMAL_SUBMIT_CORRELATION = (
    "questionVersionId",
    "attemptId",
    "kpId",
    "lesson_session_id",
    "practice_kind",
)


def default_context() -> dict[str, Any]:
    return {
        "runtime_available": True,
        "auth_tenant_id": "1",
        "auth_student_id": "2",
        "lesson_id": "les_1",
        "lesson_status": "active",
        "lesson_session_version": 2,
        "plan_version_id": 3,
        "course_id": "course_math_demo",
        "course_version": 4,
        "scene_id": "scene_kp1_s1",
        "scene_version": 1,
        "last_applied_classroom_seq": 11,
        "seen_event_ids": [],
        "applied_commands": {},
        "gate_permitted": True,
        "prompt_actions": ["submit", "hint", "check_step", "question"],
    }


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _get_path(obj: Any, dotted: str) -> Any:
    cur = obj
    for part in dotted.split("."):
        cur = cur[part]
    return cur


def _set_path(obj: Any, dotted: str, value: Any) -> None:
    parts = dotted.split(".")
    cur = obj
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = value


def _pop_path(obj: Any, dotted: str) -> None:
    parts = dotted.split(".")
    cur = obj
    for part in parts[:-1]:
        cur = cur[part]
    cur.pop(parts[-1], None)


def command_fingerprint(message: dict[str, Any]) -> str:
    return json.dumps(
        {
            "type": message.get("type"),
            "target": message.get("target"),
            "payload": message.get("payload"),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _result(
    decision: str,
    code: str,
    *,
    retryable: bool = False,
    duplicate: bool = False,
) -> dict[str, Any]:
    return {
        "decision": decision,
        "code": code,
        "retryable": retryable,
        "duplicate": duplicate,
    }


def _reject(code: str, *, retryable: bool = False) -> dict[str, Any]:
    return _result("reject", code, retryable=retryable)


def validate_bridge_message(
    message: dict[str, Any], ctx: dict[str, Any]
) -> dict[str, Any]:
    """按 docs/openmaic-bridge-contract.md 第 3–8 节解释一条命令/事件。

    这是契约的可执行参考实现，只覆盖测试所需的信封、身份、版本、gate、
    幂等与顺序规则；后续实现在服务端落地时需保持同样的判定顺序。
    """
    if not ctx.get("runtime_available", True):
        return _reject("bridge_runtime_unavailable", retryable=True)
    if not isinstance(message, dict):
        return _reject("bridge_binding_missing")
    if message.get("schema_version") != SCHEMA_VERSION:
        return _reject("bridge_unsupported_version")
    kind = message.get("message_kind")
    if kind not in ("command", "event"):
        return _reject("bridge_binding_missing")
    for field in REQUIRED_TOP:
        if field not in message:
            return _reject("bridge_binding_missing")
    actor = message["actor"]
    binding = message["binding"]
    payload = message["payload"]
    if not isinstance(actor, dict) or not isinstance(binding, dict):
        return _reject("bridge_binding_missing")
    if not isinstance(payload, dict):
        return _reject("bridge_binding_missing")
    for field in REQUIRED_ACTOR:
        if field not in actor:
            return _reject("bridge_binding_missing")
    for field in REQUIRED_BINDING:
        if field not in binding:
            return _reject("bridge_binding_missing")

    if kind == "command":
        if message["type"] not in COMMAND_TYPES:
            return _reject("bridge_binding_missing")
        if message["source"] != "bff" or message["target"] != "openmaic_classroom":
            return _reject("bridge_binding_missing")
        if "expected_lesson_session_version" not in message:
            return _reject("bridge_binding_missing")
    else:
        if message["type"] not in EVENT_TYPES:
            return _reject("bridge_binding_missing")
        if message["source"] != "openmaic_classroom" or message["target"] != "bff":
            return _reject("bridge_binding_missing")
        if not isinstance(message.get("classroom_seq"), int):
            return _reject("bridge_binding_missing")

    # 身份与归属：以认证态为准，actor 与 binding 都必须一致。
    if (
        str(actor["tenant_id"]) != str(ctx["auth_tenant_id"])
        or str(actor["student_id"]) != str(ctx["auth_student_id"])
        or str(binding["tenant_id"]) != str(ctx["auth_tenant_id"])
        or str(binding["student_id"]) != str(ctx["auth_student_id"])
        or str(binding["lesson_id"]) != str(ctx["lesson_id"])
    ):
        return _reject("bridge_identity_mismatch")
    if ctx.get("lesson_status", "active") != "active":
        return _reject("bridge_version_mismatch")

    # 版本绑定：计划、课程、场景与课次级版本必须全部匹配。
    if (
        binding["plan_version_id"] != ctx["plan_version_id"]
        or binding["course_id"] != ctx["course_id"]
        or binding["course_version"] != ctx["course_version"]
        or binding["scene_id"] != ctx["scene_id"]
        or binding["scene_version"] != ctx["scene_version"]
        or binding["lesson_session_version"] != ctx["lesson_session_version"]
    ):
        return _reject("bridge_version_mismatch")
    if kind == "command":
        if message["expected_lesson_session_version"] != ctx["lesson_session_version"]:
            return _reject("version_conflict")

    if message["type"] == "question.bypass_asked":
        if payload.get("forward_to_turn") is not False:
            return _reject("bridge_gate_required")
    if message["type"] == "classroom.set_required_gate":
        if payload.get("locked") is False:
            if not payload.get("gate_id") or not ctx.get("gate_permitted", False):
                return _reject("bridge_gate_required")
    if message["type"] == "gate.submitted":
        if not payload.get("gate_id") or not ctx.get("gate_permitted", False):
            return _reject("bridge_gate_required")
    if message["type"] == "formal.answer_submitted":
        for field in FORMAL_SUBMIT_CORRELATION:
            if not payload.get(field):
                return _reject("bridge_binding_missing")
        if "submit" not in ctx.get("prompt_actions", []):
            return _reject("action_not_allowed")

    if kind == "command":
        applied = ctx.get("applied_commands", {})
        message_id = message["message_id"]
        if message_id in applied:
            if applied[message_id] != command_fingerprint(message):
                return _reject("bridge_command_conflict")
            return _result("accept_duplicate", "ok", duplicate=True)
        return _result("accept", "ok")

    if message["message_id"] in set(ctx.get("seen_event_ids", [])):
        return _result("accept_duplicate", "ok", duplicate=True)
    seq = message["classroom_seq"]
    last = int(ctx.get("last_applied_classroom_seq", 0))
    if seq <= last:
        return _reject("bridge_stale_sequence")
    if seq > last + 1:
        return _reject("bridge_out_of_order", retryable=True)
    return _result("accept", "ok")


class ContractFixtureTest(unittest.TestCase):
    def test_valid_command_and_event_fixtures(self) -> None:
        names = sorted(p.name for p in FIXTURES_DIR.glob("*.json"))
        command_names = [n for n in names if n.startswith("command-")]
        event_names = [n for n in names if n.startswith("event-")]
        self.assertGreaterEqual(len(command_names), 5)
        self.assertGreaterEqual(len(event_names), 13)
        for name in command_names:
            message = load_fixture(name)
            ctx = default_context()
            result = validate_bridge_message(message, ctx)
            self.assertEqual(result["decision"], "accept", name)
            self.assertEqual(result["code"], "ok", name)
            self.assertEqual(message["source"], "bff", name)
            self.assertEqual(message["target"], "openmaic_classroom", name)
        for name in event_names:
            message = load_fixture(name)
            ctx = default_context()
            ctx["last_applied_classroom_seq"] = message["classroom_seq"] - 1
            result = validate_bridge_message(message, ctx)
            self.assertEqual(result["decision"], "accept", name)
            self.assertEqual(result["code"], "ok", name)
            self.assertEqual(message["source"], "openmaic_classroom", name)
            self.assertEqual(message["target"], "bff", name)

    def test_rejection_matrix(self) -> None:
        cases = load_fixture("rejection-matrix.json")
        self.assertGreaterEqual(len(cases), 15)
        for case in cases:
            with self.subTest(case=case["name"]):
                base = load_fixture(case["base"])
                ctx = default_context()
                ctx.update(case.get("context", {}))
                if ctx.pop("already_applied_base_command", False):
                    ctx["applied_commands"][base["message_id"]] = command_fingerprint(base)
                message = copy.deepcopy(base)
                for dotted, value in case.get("set", {}).items():
                    _set_path(message, dotted, value)
                for dotted in case.get("unset", []):
                    _pop_path(message, dotted)
                result = validate_bridge_message(message, ctx)
                expect = case["expect"]
                self.assertEqual(result["decision"], expect["decision"])
                self.assertEqual(result["code"], expect["code"])
                self.assertEqual(result["retryable"], expect["retryable"])
                if "duplicate" in expect:
                    self.assertEqual(result["duplicate"], expect["duplicate"])
                self.assertIn("correlation_id", message)

    def test_receipt_and_submit_mapping_fixtures(self) -> None:
        receipt = load_fixture("receipt-duplicate.json")
        for field in (
            "schema_version",
            "message_kind",
            "command_id",
            "correlation_id",
            "status",
            "code",
            "duplicate",
            "applied_lesson_session_version",
            "resource",
            "received_at_ms",
        ):
            self.assertIn(field, receipt)
        self.assertEqual(receipt["schema_version"], SCHEMA_VERSION)
        self.assertEqual(receipt["message_kind"], "receipt")
        self.assertEqual(receipt["status"], "duplicate")
        self.assertTrue(receipt["duplicate"])

        action_fixture = load_fixture("action-formal-submit.json")
        action = action_fixture["action"]
        correlation = action_fixture["correlation"]
        self.assertEqual(action["type"], "submit")
        self.assertTrue(action["action_id"])
        self.assertIsInstance(action["expected_version"], int)
        self.assertNotIn("attemptId", action)
        for field in FORMAL_SUBMIT_CORRELATION:
            self.assertIn(field, correlation)
        self.assertIn(correlation["practice_kind"], ("practice", "review"))

        submit_event = load_fixture("event-formal-submit.json")
        for field in FORMAL_SUBMIT_CORRELATION:
            self.assertEqual(submit_event["payload"][field], correlation[field])
        self.assertEqual(submit_event["binding"]["lesson_id"], correlation["lesson_session_id"])
        self.assertEqual(submit_event["binding"]["kp_id"], correlation["kpId"])

        bypass = load_fixture("event-bypass-question.json")
        self.assertIs(bypass["payload"]["forward_to_turn"], False)
        self.assertNotIn("action_id", bypass["payload"])
        self.assertNotIn("expected_version", bypass["payload"])

        for name, expected in (
            ("event-playback-breakpoint.json", "playback.breakpoint_saved"),
            ("event-widget-interaction.json", "interaction.widget_changed"),
            ("event-help-requested.json", "question.help_requested"),
        ):
            fixture = load_fixture(name)
            self.assertEqual(fixture["type"], expected)
            self.assertIn("payload", fixture)


class BridgeApiContractTest(ApiTestBase):
    def test_full_flow_gate_version_replay_and_state_reconciliation(self) -> None:
        db = self.make_db(credits=2)
        grader = FakeGrader(verdict=1, score=1.0, detail="正确")
        app = self.make_app(db, grader=grader)
        client = TestClient(app)
        self.login(client)

        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]
        self.assertTrue(opened["created"])
        self.assertEqual(opened["snapshot"]["version"], 1)
        self.assertIsNone(opened["snapshot"]["prompt"])
        self.assertIsNone(opened["snapshot"]["in_progress_turn_id"])

        # 开课幂等：重复 POST 不重复扣费/建课。
        reopened = self.open_lesson(client)
        self.assertFalse(reopened["created"])
        self.assertEqual(reopened["lesson_id"], lesson_id)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM credit_txn WHERE reason=2").fetchone()[0],
                1,
            )

        # 刷新/重连先 GET /state 对账：权威快照一致。
        before_start = self.state(client, lesson_id)
        self.assertEqual(before_start["version"], 1)
        self.assertIsNone(before_start["prompt"])
        self.assertEqual(before_start["timeline"], [])

        # start：action_id + expected_version 驱动首轮，SSE seq 单调。
        start_action = self.action("start", 1)
        start_events = self.turn(client, lesson_id, start_action)
        self.assertEqual(start_events[0]["type"], "turn_started")
        self.assertEqual(start_events[0]["action_type"], "start")
        self.assertEqual(start_events[0]["expected_version"], 1)
        self.assertEqual(start_events[-1]["type"], "turn_completed")
        start_snapshot = start_events[-1]["snapshot"]
        self.assertEqual(start_snapshot["version"], 2)
        self.assertEqual(start_snapshot["prompt"]["kind"], "continue")
        self.assertEqual(
            [a["id"] for a in start_snapshot["prompt"]["actions"]],
            ["continue", "rephrase", "skip", "question"],
        )
        start_turn_id = start_events[0]["turn_id"]
        max_seq_after_start = max(e["seq"] for e in start_events)

        # 过期 expected_version（新 action_id）→ 409 version_conflict + snapshot。
        conflict = self.turn(
            client, lesson_id, self.action("continue", 1), expected_status=409
        )
        body = conflict.json()
        self.assertEqual(body["error"]["code"], "version_conflict")
        self.assertFalse(body["error"]["retryable"])
        self.assertEqual(body["snapshot"]["version"], 2)
        self.assertEqual(body["snapshot"]["prompt"], start_snapshot["prompt"])

        # 动作 gate：ContinuePrompt 不允许 submit → 400 action_not_allowed。
        illegal = self.turn(
            client,
            lesson_id,
            self.action("submit", 2, input={"kind": "short_text", "text": "x"}),
            expected_status=400,
        )
        self.assertEqual(illegal.json()["error"]["code"], "action_not_allowed")

        # 已完成的 start 用旧 expected_version 重试：仍是 200 回放流，不重复执行。
        replay_start = self.turn(client, lesson_id, start_action)
        self.assertEqual([e["type"] for e in replay_start], ["turn_completed"])
        self.assertTrue(replay_start[0]["replayed"])
        self.assertEqual(replay_start[0]["turn_id"], start_turn_id)
        self.assertGreater(replay_start[0]["seq"], max_seq_after_start)
        self.assertEqual(replay_start[0]["snapshot"]["version"], 2)

        # 推进到例题 prompt（continue 链），再到练习 prompt（skip）。
        example_state, _ = self.advance_until(
            client,
            lesson_id,
            lambda prompt, _snap: prompt.get("kind") == "question"
            and prompt.get("stage") == "example",
        )
        example_prompt = example_state["prompt"]
        self.assertIn("submit", [a["id"] for a in example_prompt["actions"]])
        self.assertIn("skip", [a["id"] for a in example_prompt["actions"]])
        skip_events = self.turn(
            client, lesson_id, self.action("skip", example_state["version"])
        )
        practice_snapshot = skip_events[-1]["snapshot"]
        practice_prompt = practice_snapshot["prompt"]
        self.assertEqual(practice_prompt["kind"], "question")
        self.assertEqual(practice_prompt["stage"], "practice")
        self.assertEqual(
            [a["id"] for a in practice_prompt["actions"]],
            ["submit", "hint", "check_step", "question"],
        )

        # hint 只改提示，不新增 timeline、不判分。
        timeline_before_hint = len(practice_snapshot["timeline"])
        hint_events = self.turn(
            client, lesson_id, self.action("hint", practice_snapshot["version"])
        )
        hinted = hint_events[-1]["snapshot"]
        self.assertEqual(len(hinted["timeline"]), timeline_before_hint)
        self.assertEqual(hinted["prompt"]["hint"]["level"], 1)
        self.assertEqual(len(grader.calls), 0)

        # 正式提交：现有 submit 路径判题一次。
        submitted_input = {
            "kind": "numeric",
            "values": {"R": "5.0", "P": "36", "W": "8640"},
        }
        submit_action = self.action(
            "submit", hinted["version"], input=submitted_input, think_s=12.5
        )
        submit_events = self.turn(client, lesson_id, submit_action)
        final_snapshot = submit_events[-1]["snapshot"]
        submit_turn_id = submit_events[0]["turn_id"]
        self.assertEqual(final_snapshot["prompt"]["kind"], "feedback")
        self.assertEqual(final_snapshot["prompt"]["stage"], "practice")
        self.assertEqual(final_snapshot["prompt"]["verdict"], "correct")
        self.assertEqual(final_snapshot["timeline"][-1]["kind"], "practice")
        self.assertEqual(len(grader.calls), 1)
        with closing(sqlite3.connect(db)) as conn:
            answers_after_submit = conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0]
        self.assertEqual(answers_after_submit, 1)

        # GET /state 是权威重建来源：与终帧快照一致。
        reconciled = self.state(client, lesson_id)
        self.assertEqual(reconciled["version"], final_snapshot["version"])
        self.assertEqual(reconciled["prompt"], final_snapshot["prompt"])
        self.assertEqual(reconciled["timeline"], final_snapshot["timeline"])
        self.assertEqual(reconciled["progress"], final_snapshot["progress"])
        self.assertIsNone(reconciled["in_progress_turn_id"])

        # 断线后重发同一 submit action_id（旧 expected_version）：
        # 只回放、不重判、不新增 answer、version 不变。
        replay_submit = self.turn(client, lesson_id, submit_action)
        self.assertEqual([e["type"] for e in replay_submit], ["turn_completed"])
        self.assertTrue(replay_submit[0]["replayed"])
        self.assertEqual(replay_submit[0]["turn_id"], submit_turn_id)
        self.assertEqual(replay_submit[0]["snapshot"]["version"], final_snapshot["version"])
        self.assertEqual(replay_submit[0]["snapshot"]["prompt"], final_snapshot["prompt"])
        self.assertEqual(len(grader.calls), 1)
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0],
                answers_after_submit,
            )
            self.assertEqual(
                conn.execute("SELECT version FROM lesson_session WHERE id=1").fetchone()[0],
                final_snapshot["version"],
            )

    def test_cross_identity_unauth_and_origin_rejected(self) -> None:
        db = self.make_db(credits=2)
        app = self.make_app(db)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]

        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute(
                "INSERT INTO app_user(id, tenant_id, email, display_name, role, "
                "status, created_at, updated_at) VALUES (3, 1, 'second@example.com', "
                "'Second Student', 0, 0, ?, ?)",
                (self.clock[0], self.clock[0]),
            )
        other = TestClient(app)
        other.cookies.set(
            "ait_session", app.state.service.make_session_cookie(3, now_ms=self.clock[0])
        )
        self.assertEqual(other.get("/api/me").status_code, 200)

        # 第二学生不能读取/推进第一学生的 lesson，且不产生副作用。
        state_resp = other.get(f"/api/lessons/{lesson_id}/state")
        self.assertEqual(state_resp.status_code, 404)
        self.assertEqual(state_resp.json()["error"]["code"], "lesson_not_found")
        turn_resp = other.post(
            f"/api/lessons/{lesson_id}/turn",
            json={"action": self.action("start", 1)},
        )
        self.assertEqual(turn_resp.status_code, 404)
        self.assertEqual(turn_resp.json()["error"]["code"], "lesson_not_found")
        with closing(sqlite3.connect(db)) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM turn_idempotency").fetchone()[0], 0
            )
            self.assertEqual(
                conn.execute("SELECT version FROM lesson_session WHERE id=1").fetchone()[0], 1
            )

        # 未登录 → 401；非法 Origin → 403 forbidden，均不改变状态。
        anonymous = TestClient(app)
        unauth = anonymous.get(f"/api/lessons/{lesson_id}/state")
        self.assertEqual(unauth.status_code, 401)
        self.assertEqual(unauth.json()["error"]["code"], "unauthorized")
        bad_origin = client.post(
            f"/api/lessons/{lesson_id}/turn",
            json={"action": self.action("start", 1)},
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(bad_origin.status_code, 403)
        self.assertEqual(bad_origin.json()["error"]["code"], "forbidden")
        self.assertEqual(self.state(client, lesson_id)["version"], 1)


if __name__ == "__main__":
    unittest.main()
