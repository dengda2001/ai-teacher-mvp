"""MAIC-04 原生课堂网关测试。

覆盖：桥接命令生成、课堂事件路由与副作用隔离、必须 gate（gate_id/许可）、
旁路追问不进入 /turn、题前求助走受控后端路径、正式 submit 与断点恢复、
断线/刷新恢复不重复写证据、课堂状态与教学真相分离、无旧阅读定时器驱动。
"""
from __future__ import annotations

import copy
import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

import app.lesson_plan as lp
import app.openmaic_scenes as scenes
import app.source_units as su
from app.openmaic_bridge import validate_bridge_message
from app.openmaic_classroom import (
    ClassroomController,
    derive_gate,
    map_formal_submit,
)
from tests.test_api_bff import ApiTestBase, FakeGrader

ROOT = Path(__file__).resolve().parents[1]
PHYSICS_SRC = ROOT / "data/source/ch23.html"
ANNOTATIONS = ROOT / "tests/fixtures/openmaic_scenes/physics_heat.annotations.json"


def _plans() -> list[dict[str, Any]]:
    structure = su.read_source_structure(PHYSICS_SRC, root=ROOT)
    plan = lp.build_default_plan(structure)
    annotations = scenes.load_annotations(ANNOTATIONS)
    kp_input = scenes.build_kp_input_from_t43_plan(
        plan, structure, "heat", annotations
    )
    result = scenes.generate_scene_plans(kp_input)
    if not result["ok"]:
        raise AssertionError(result["rejected"])
    return result["plans"]


def _binding(snapshot: dict[str, Any], lesson_id: str) -> dict[str, Any]:
    plan_info = (snapshot.get("lesson") or {}).get("plan") or {}
    return {
        "tenant_id": "1",
        "student_id": "2",
        "lesson_id": lesson_id,
        "plan_version_id": int(plan_info.get("version_id") or 1),
        "course_id": "course_heat_demo",
        "course_version": 1,
    }


class OpenmaicClassroomTest(ApiTestBase):
    def _setup_lesson(self):
        db = self.make_db(credits=2)
        grader = FakeGrader(verdict=1, score=1.0, detail="正确")
        app = self.make_app(db, grader=grader)
        client = TestClient(app)
        self.login(client)
        opened = self.open_lesson(client)
        lesson_id = opened["lesson_id"]
        snapshot = opened["snapshot"]
        plans = _plans()
        binding = _binding(snapshot, lesson_id)
        controller = ClassroomController(binding, plans, snapshot=snapshot)
        return {
            "db": db,
            "grader": grader,
            "app": app,
            "client": client,
            "lesson_id": lesson_id,
            "snapshot": snapshot,
            "plans": plans,
            "binding": binding,
            "controller": controller,
        }

    def _next_event(
        self,
        ctx: dict[str, Any],
        event_type: str,
        payload: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        controller = ctx["controller"]
        message = controller.make_event(event_type, payload, **kwargs)
        outcome = controller.handle_event(message)
        return {"message": message, "outcome": outcome}

    def test_concurrent_replay_and_import_are_scoped_to_one_classroom(self):
        ctx = self._setup_lesson()
        controller = ctx["controller"]
        snapshot = ctx["snapshot"]
        message = controller.make_event("classroom.error", {"error_code": "offline"})
        barrier = Barrier(8)

        def replay(_):
            barrier.wait(timeout=5)
            return controller.handle_event(message)["decision"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            decisions = list(pool.map(replay, range(8)))
        self.assertEqual(decisions.count("accept"), 1)
        self.assertEqual(decisions.count("accept_duplicate"), 7)
        self.assertEqual(len(controller.state["errors"]), 1)
        saved = json.loads(json.dumps(controller.export_state()))
        restored = ClassroomController(ctx["binding"], ctx["plans"], snapshot=snapshot, state=saved)
        self.assertEqual(restored.handle_event(message)["decision"], "accept_duplicate")
        self.assertEqual(restored.export_state(), saved)
        for field in ("lesson_id", "student_id", "tenant_id", "course_id"):
            binding = {**ctx["binding"], field: "unrelated"}
            current = {**snapshot, "lesson_id": binding["lesson_id"]}
            other = ClassroomController(binding, ctx["plans"], snapshot=current, state=saved)
            self.assertEqual(other.state["errors"], [])
            self.assertEqual(other.state["last_classroom_seq"], 0)
        changed = {**snapshot, "prompt": {"kind": "question", "stage": "review",
                                         "prompt_id": "new", "question_id": "new"}}
        other = ClassroomController(ctx["binding"], ctx["plans"], snapshot=changed, state=saved)
        self.assertEqual(other.state["errors"], [])
        self.assertEqual(other.state["last_classroom_seq"], 0)

    def test_invalid_playback_indices_leave_sequence_available_for_retry(self):
        ctx = self._setup_lesson()
        controller = ctx["controller"]
        limit = len(ctx["plans"][0]["scene"]["actions"])
        for event_type in (
            "playback.position_changed", "playback.breakpoint_saved",
            "playback.action_executed", "replay.requested",
        ):
            message = controller.make_event(event_type, {"action_index": 0})
            before = controller.export_state()
            for source in ("binding", "payload"):
                for invalid in ("bad", False, -1, limit, 1.5, None, []):
                    with self.subTest(event_type=event_type, source=source, invalid=invalid):
                        message[source]["action_index"] = invalid
                        self.assertEqual(controller.handle_event(message)["code"], "bridge_version_mismatch")
                        self.assertEqual(controller.export_state(), before)
                message[source]["action_index"] = 0
            self.assertEqual(controller.handle_event(message)["decision"], "accept")

    def test_audio_end_requires_current_live_position_and_continue_permission(self):
        ctx = self._setup_lesson()
        controller = ctx["controller"]
        payload = {"request_id": "a", "segment_id": ctx["plans"][0]["segment_id"], "turn_id": "t"}

        def event(kind, **changes):
            outcome = self._next_event(ctx, "voice." + kind, {**payload, **changes})["outcome"]
            self.assertTrue(outcome["accepted"], outcome)
            return outcome.get("continue_trigger")

        event("position")
        self.assertIs(event("audio_ended"), False)
        snapshot = self.turn(ctx["client"], ctx["lesson_id"], self.action("start", 1))[-1]["snapshot"]
        controller.apply_snapshot(snapshot)
        self.assertIs(event("audio_ended"), False)
        event("position")
        self.assertIs(event("audio_ended", request_id="unknown"), False)
        self.assertIs(event("audio_ended", turn_id="wrong"), False)
        self.assertIs(event("audio_ended", segment_id="wrong"), False)
        event("position", request_id="b")
        self.assertIs(event("audio_ended"), False)
        self.assertIs(event("audio_ended", request_id="b"), True)
        self.assertIs(event("audio_ended", request_id="b"), False)
        event("position", request_id="c")
        controller.apply_snapshot({**snapshot, "version": 3})
        self.assertIs(event("audio_ended", request_id="c"), False)
        event("position", request_id="d")
        controller.apply_snapshot({**snapshot, "version": 4, "prompt": {
            "kind": "question", "stage": "practice", "prompt_id": "locked",
            "actions": [{"id": "continue"}],
        }})
        event("position", request_id="d")
        self.assertIs(event("audio_ended", request_id="d"), False)
        self.assertEqual(controller.state["voice"]["ended_requests"], ["b"])

    def test_classroom_commands_events_gate_and_no_teaching_side_effects(self):
        ctx = self._setup_lesson()
        client = ctx["client"]
        lesson_id = ctx["lesson_id"]
        plans = ctx["plans"]
        controller: ClassroomController = ctx["controller"]
        snapshot = ctx["snapshot"]
        slide_plan, interactive_plan = plans[0], plans[1]
        slide_scene = slide_plan["scene"]["id"]
        interactive_scene = interactive_plan["scene"]["id"]

        # 首轮恢复指令与同步/播放命令均通过桥接契约校验。
        reconcile = controller.reconcile(snapshot)
        self.assertEqual(reconcile["mode"], "start")
        self.assertEqual(reconcile["expected_version"], 1)
        self.assertIsNone(reconcile["reuse_action_id"])

        sync_cmd = controller.build_sync_command(snapshot)
        self.assertEqual(sync_cmd["type"], "classroom.sync_snapshot")
        self.assertFalse(sync_cmd["payload"]["gate"]["locked"])
        verdict = validate_bridge_message(sync_cmd, controller._context(sync_cmd))
        self.assertEqual(verdict["decision"], "accept", verdict)
        play_cmd = controller.build_play_segment_command(snapshot, slide_plan)
        self.assertEqual(play_cmd["type"], "classroom.play_segment")
        verdict = validate_bridge_message(play_cmd, controller._context(play_cmd))
        self.assertEqual(verdict["decision"], "accept", verdict)

        # 真实后端 start：教学进度只由 /turn 推进。
        start_action = self.action("start", 1)
        start_events = self.turn(client, lesson_id, start_action)
        start_snapshot = start_events[-1]["snapshot"]
        self.assertEqual(start_snapshot["version"], 2)
        self.assertEqual(start_snapshot["prompt"]["kind"], "continue")
        controller.apply_snapshot(start_snapshot)
        sync_cmd = controller.build_sync_command(start_snapshot)
        self.assertEqual(
            [a["id"] for a in sync_cmd["payload"]["prompt"]["actions"]],
            ["continue", "rephrase", "skip", "question"],
        )
        verdict = validate_bridge_message(sync_cmd, controller._context(sync_cmd))
        self.assertEqual(verdict["decision"], "accept", verdict)

        # 位置/断点/审计/互动/旁路追问/题前求助/白板/语音/回放/页切换
        r = self._next_event(
            ctx,
            "playback.position_changed",
            {"scene_id": slide_scene, "action_index": 2, "reason": "play"},
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(controller.state["browse_position"]["action_index"], 2)

        r = self._next_event(
            ctx,
            "playback.breakpoint_saved",
            {
                "segment_id": slide_plan["segment_id"],
                "scene_id": slide_scene,
                "action_index": 3,
                "paused_reason": "question",
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(
            controller.state["breakpoints"][slide_plan["segment_id"]]["action_index"],
            3,
        )

        r = self._next_event(
            ctx,
            "playback.action_executed",
            {
                "action_type": "speech",
                "action_index": 0,
                "target_ids": ["text_title_demo"],
                "duration_ms": 1200,
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)

        r = self._next_event(
            ctx,
            "interaction.widget_changed",
            {
                "widget_action": "widget_setState",
                "target_ids": ["#power-display"],
                "variables": {"current_a": 2.5, "resistance_ohm": 20},
                "state_hash": "hash-1",
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(controller.state["widget_state"]["current_a"], 2.5)

        # 非四类 widget action 被拒且不消耗序号/不写状态。
        last_seq = controller.state["last_classroom_seq"]
        bad_widget = controller.make_event(
            "interaction.widget_changed",
            {
                "widget_action": "spotlight",
                "target_ids": ["#power-display"],
                "variables": {"current_a": 9},
            },
        )
        bad_outcome = controller.handle_event(bad_widget)
        self.assertFalse(bad_outcome["accepted"])
        self.assertEqual(bad_outcome["code"], "action_not_allowed")
        self.assertEqual(controller.state["last_classroom_seq"], last_seq)
        self.assertNotIn(9, controller.state["widget_state"].values())

        # 讲解中旁路追问：只记录，不调 /turn question、不触发 followup_agent。
        r = self._next_event(
            ctx,
            "question.bypass_asked",
            {
                "classroom_chat_turn_id": "chat_turn_01",
                "scene_id": slide_scene,
                "selection": {"sceneId": slide_scene, "agents": []},
                "question": "为什么电流越大越热？",
                "answer_ref": "chat_fragment_1",
                "forward_to_turn": False,
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(r["outcome"]["route"], "bypass_recorded")
        self.assertFalse(r["outcome"]["call_turn"])
        self.assertFalse(r["outcome"]["forwarded_to_turn"])
        self.assertIsNone(r["outcome"]["student_action"])
        self.assertEqual(len(controller.state["dialogue"]), 1)

        # 讲解中题前求助走后端 question 受控路径，不直接回答。
        r = self._next_event(
            ctx,
            "question.help_requested",
            {
                "prompt_id": start_snapshot["prompt"]["prompt_id"],
                "question_id": "iv_explain",
                "text": "这段没懂",
                "stage": "explain",
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(r["outcome"]["route"], "backend_question")
        self.assertFalse(r["outcome"]["direct_answer"])
        self.assertTrue(r["outcome"]["requires_backend_action"])

        r = self._next_event(
            ctx,
            "whiteboard.updated",
            {"board_id": "wb_1", "revision": 1, "content_ref": "wb_ref_1"},
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(controller.state["whiteboard"]["revision"], 1)

        r = self._next_event(
            ctx,
            "voice.position",
            {
                "request_id": "tts_req_1",
                "segment_id": slide_plan["segment_id"],
                "turn_id": "t_1",
                "audio_cursor_ms": 500,
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        ended_payload = {
            "request_id": "tts_req_1",
            "segment_id": slide_plan["segment_id"],
            "turn_id": "t_1",
            "audio_cursor_ms": 0,
        }
        r = self._next_event(ctx, "voice.audio_ended", ended_payload)
        self.assertTrue(r["outcome"]["continue_trigger"])
        r = self._next_event(
            ctx,
            "voice.audio_ended",
            ended_payload,
            message_id="evt:voice_audio_ended:dup",
        )
        self.assertFalse(r["outcome"]["continue_trigger"])
        self.assertTrue(r["outcome"]["duplicate_effect"])

        # 回看/同阶段普通页切换只改课堂浏览位置，不改教学进度。
        r = self._next_event(
            ctx,
            "replay.requested",
            {
                "target_kp_id": slide_plan["kp_id"],
                "scene_id": slide_scene,
                "action_index": 0,
                "from_stage": "explain",
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(controller.state["browse_position"]["reason"], "replay")
        r = self._next_event(
            ctx,
            "page.switch_requested",
            {
                "target_scene_id": interactive_scene,
                "target_scene_version": interactive_plan["scene_version"],
                "from_scene_id": slide_scene,
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(controller.state["browse_position"]["scene_id"], interactive_scene)
        r = self._next_event(
            ctx,
            "page.switch_requested",
            {
                "target_scene_id": slide_scene,
                "target_scene_version": slide_plan["scene_version"],
                "from_scene_id": interactive_scene,
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)

        # 非法版本 / 跨场景页切换被拒。
        bad_switch = controller.make_event(
            "page.switch_requested",
            {
                "target_scene_id": "scene_unknown",
                "target_scene_version": 1,
                "from_scene_id": slide_scene,
            },
        )
        self.assertEqual(
            controller.handle_event(bad_switch)["code"], "bridge_version_mismatch"
        )

        # 重复事件 -> accept_duplicate；乱序/过期/跨身份被拒且无副作用。
        dup = controller.handle_event(r["message"])
        self.assertEqual(dup["decision"], "accept_duplicate")
        self.assertTrue(dup["duplicate"])
        last_seq = controller.state["last_classroom_seq"]
        stale = controller.make_event("whiteboard.updated", {}, classroom_seq=last_seq - 1)
        self.assertEqual(controller.handle_event(stale)["code"], "bridge_stale_sequence")
        gap = controller.make_event("whiteboard.updated", {}, classroom_seq=last_seq + 2)
        gap_outcome = controller.handle_event(gap)
        self.assertEqual(gap_outcome["code"], "bridge_out_of_order")
        self.assertTrue(gap_outcome["retryable"])
        cross = controller.make_event(
            "whiteboard.updated",
            {"board_id": "wb_bad", "revision": 9, "content_ref": "x"},
            actor_overrides={"student_id": "3"},
        )
        self.assertEqual(
            controller.handle_event(cross)["code"], "bridge_identity_mismatch"
        )
        self.assertNotEqual(controller.state["whiteboard"].get("board_id"), "wb_bad")

        r = self._next_event(
            ctx,
            "classroom.error",
            {
                "error_code": "RUNTIME_UNAVAILABLE",
                "message": "runtime down",
                "retryable": True,
                "location": "playback",
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(r["outcome"]["route"], "fallback")
        self.assertEqual(r["outcome"]["fallback"], "native_openmaic_entry")

        # 所有课堂事件都未改变后端教学进度/证据。
        backend_state = self.state(client, lesson_id)
        self.assertEqual(backend_state["version"], 2)
        self.assertEqual(backend_state["prompt"], start_snapshot["prompt"])
        self.assertEqual(backend_state["timeline"], start_snapshot["timeline"])
        self.assertEqual(len(ctx["grader"].calls), 0)
        with closing(sqlite3.connect(ctx["db"])) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 0)

        # runtime 不可用时事件被拒并保持回退语义。
        offline_binding = {**ctx["binding"], "runtime_available": False}
        offline = ClassroomController(offline_binding, plans, snapshot=backend_state)
        offline_event = offline.make_event(
            "playback.position_changed",
            {"scene_id": slide_scene, "action_index": 1, "reason": "play"},
        )
        offline_outcome = offline.handle_event(offline_event)
        self.assertEqual(offline_outcome["code"], "bridge_runtime_unavailable")
        self.assertTrue(offline_outcome["retryable"])
        self.assertIsNone(offline.state["browse_position"])

        # 推进到必答练习 prompt：gate 锁定，带 gate_id 且需后端许可。
        practice_state, _ = self.advance_until(
            client,
            lesson_id,
            lambda prompt, _snap: prompt.get("kind") == "question"
            and prompt.get("stage") == "practice",
        )
        controller.apply_snapshot(practice_state)
        gate = derive_gate(practice_state)
        self.assertTrue(gate["locked"])
        self.assertTrue(gate["gate_id"].startswith("gate:"))
        self.assertIn("submit", gate["allowed_actions"])
        gate_cmd = controller.build_set_gate_command(practice_state)
        self.assertTrue(gate_cmd["payload"]["locked"])
        self.assertEqual(gate_cmd["payload"]["gate_id"], gate["gate_id"])
        verdict = validate_bridge_message(gate_cmd, controller._context(gate_cmd))
        self.assertEqual(verdict["decision"], "accept", verdict)

        # gate 锁定期间不能靠同阶段页切换绕过。
        browse_before = copy.deepcopy(controller.state["browse_position"])
        blocked_switch = controller.make_event(
            "page.switch_requested",
            {
                "target_scene_id": slide_scene,
                "target_scene_version": slide_plan["scene_version"],
                "from_scene_id": interactive_scene,
            },
        )
        blocked = controller.handle_event(blocked_switch)
        self.assertFalse(blocked["accepted"])
        self.assertEqual(blocked["code"], "bridge_gate_required")
        self.assertEqual(controller.state["browse_position"], browse_before)

        before = controller.export_state()
        bypass = controller.make_event("question.bypass_asked", {"forward_to_turn": False})
        self.assertEqual(controller.handle_event(bypass)["code"], "bridge_gate_required")
        self.assertEqual(controller.handle_event(bypass, start_snapshot)["code"], "bridge_version_mismatch")
        self.assertEqual(controller.export_state(), before)
        for stale in ({"gate_id": "old"}, {"question_id": "old"}, {"stage_id": "old"}):
            help_payload = {
                "prompt_id": practice_state["prompt"]["prompt_id"],
                "stage": "practice",
                "question_id": practice_state["prompt"]["question_id"],
                **stale,
            }
            result = self._next_event(ctx, "question.help_requested", help_payload)
            self.assertFalse(result["outcome"]["accepted"])
            pending = {"action_id": "old", **stale}
            self.assertEqual(controller.reconcile(practice_state, pending_action=pending)["mode"], "reject")
            self.assertEqual(controller.export_state(), before)
        old_attempt = controller.build_sync_command(practice_state)["payload"]["attemptId"]

        # 题前求助只走后端 hint，不直接回答。
        r = self._next_event(
            ctx,
            "question.help_requested",
            {
                "prompt_id": practice_state["prompt"]["prompt_id"],
                "question_id": practice_state["prompt"]["question_id"],
                "text": "告诉我答案",
                "stage": "practice",
            },
        )
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(r["outcome"]["route"], "backend_hint")
        self.assertEqual(r["outcome"]["suggested_action_type"], "hint")
        self.assertFalse(r["outcome"]["direct_answer"])
        self.assertEqual(
            self.state(client, lesson_id)["version"], practice_state["version"]
        )

        # 真实后端 hint：回到同题、gate_id 随 prompt_id 更新。
        hint_action = self.action("hint", practice_state["version"])
        hint_events = self.turn(client, lesson_id, hint_action)
        hinted_state = hint_events[-1]["snapshot"]
        self.assertEqual(hinted_state["version"], practice_state["version"] + 1)
        self.assertEqual(
            hinted_state["prompt"]["question_id"], practice_state["prompt"]["question_id"]
        )
        self.assertNotEqual(
            hinted_state["prompt"]["prompt_id"], practice_state["prompt"]["prompt_id"]
        )
        controller.apply_snapshot(hinted_state)
        new_gate = derive_gate(hinted_state)
        self.assertNotEqual(new_gate["gate_id"], gate["gate_id"])

        # 旧 gate_id 被拒；新 gate_id 仅路由到后端，不在课堂本地解锁。
        bad_gate_event = controller.make_event(
            "gate.submitted",
            {
                "gate_id": gate["gate_id"],
                "questionVersionId": hinted_state["prompt"]["question_id"],
                "attemptId": "attempt_gate_old",
                "lesson_session_id": lesson_id,
                "kpId": practice_state["prompt"]["kp_id"],
                "response": {"kind": "short_text", "text": "I = U/R"},
            },
        )
        self.assertEqual(
            controller.handle_event(bad_gate_event)["code"], "bridge_gate_required"
        )
        attempt = controller.build_sync_command(hinted_state)["payload"]["attemptId"]
        self.assertNotEqual(attempt, old_attempt)
        gate_payload = {
            "gate_id": new_gate["gate_id"],
            "questionVersionId": hinted_state["prompt"]["question_id"],
            "attemptId": attempt,
            "lesson_session_id": lesson_id,
            "kpId": practice_state["prompt"]["kp_id"],
            "response": {"kind": "short_text", "text": "I = U/R"},
        }
        r = self._next_event(ctx, "gate.submitted", gate_payload)
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(r["outcome"]["route"], "backend_gate_submit")
        self.assertTrue(r["outcome"]["requires_backend"])
        self.assertTrue(r["outcome"]["gate_still_locked"])
        self.assertTrue(derive_gate(controller.snapshot)["locked"])
        self.assertEqual(controller.state["snapshot_version"], hinted_state["version"])

        # 正式 submit 事件：映射到现有 /turn，后端唯一判题/写证据。
        submitted_input = {
            "kind": "numeric",
            "values": {"R": "5.0", "P": "36", "W": "8640"},
        }
        formal_payload = {
            "prompt_id": hinted_state["prompt"]["prompt_id"],
            "questionVersionId": hinted_state["prompt"]["question_id"],
            "attemptId": attempt,
            "kpId": practice_state["prompt"]["kp_id"],
            "lesson_session_id": lesson_id,
            "practice_kind": "practice",
            "input": submitted_input,
            "think_s": 12.5,
        }
        before = controller.export_state()
        for field, stale in (
            ("prompt_id", practice_state["prompt"]["prompt_id"]),
            ("questionVersionId", "old-question"),
            ("kpId", "old-kp"),
            ("attemptId", old_attempt),
            ("stage_id", "old-stage"),
            ("question_id", "old-question"),
        ):
            with self.subTest(field=field):
                bad = {**formal_payload, field: stale}
                with self.assertRaises(ValueError):
                    map_formal_submit(bad, hinted_state, ctx["binding"])
                for kind, payload in (
                    ("formal.answer_submitted", bad),
                    ("gate.submitted", {**gate_payload, field: stale}),
                ):
                    rejected = self._next_event(ctx, kind, payload)
                    self.assertEqual(rejected["outcome"]["code"], "bridge_version_mismatch")
                    self.assertEqual(controller.export_state(), before)
        r = self._next_event(ctx, "formal.answer_submitted", formal_payload)
        self.assertTrue(r["outcome"]["accepted"], r)
        self.assertEqual(r["outcome"]["route"], "backend_formal_submit")
        self.assertTrue(r["outcome"]["requires_backend"])
        self.assertFalse(r["outcome"]["call_turn"])
        self.assertEqual(
            self.state(client, lesson_id)["version"], hinted_state["version"]
        )

        mapped = map_formal_submit(
            formal_payload,
            hinted_state,
            ctx["binding"],
            action_id="b1c2e3d4-5f6a-4b7c-8d9e-0f1a2b3c4d5e",
        )
        self.assertEqual(mapped["action"]["type"], "submit")
        self.assertEqual(mapped["action"]["action_id"], "b1c2e3d4-5f6a-4b7c-8d9e-0f1a2b3c4d5e")
        self.assertEqual(mapped["action"]["expected_version"], hinted_state["version"])
        self.assertEqual(mapped["correlation"]["practice_kind"], "practice")
        submit_events = self.turn(
            client,
            lesson_id,
            mapped["action"],
        )
        final_snapshot = submit_events[-1]["snapshot"]
        self.assertEqual(final_snapshot["prompt"]["kind"], "feedback")
        self.assertEqual(final_snapshot["prompt"]["verdict"], "correct")
        self.assertEqual(final_snapshot["timeline"][-1]["kind"], "practice")
        self.assertEqual(len(ctx["grader"].calls), 1)
        with closing(sqlite3.connect(ctx["db"])) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 1)
        controller.apply_snapshot(final_snapshot)
        self.assertFalse(derive_gate(final_snapshot)["locked"])

        # 重复 formal 提交（同一 action_id）只回放，不重判/不新增 answer。
        replay = self.turn(client, lesson_id, mapped["action"])
        self.assertEqual(len(replay), 1)
        self.assertTrue(replay[0]["replayed"])
        self.assertEqual(replay[0]["snapshot"]["version"], final_snapshot["version"])
        self.assertEqual(len(ctx["grader"].calls), 1)
        with closing(sqlite3.connect(ctx["db"])) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 1)

        # 课堂独立状态在同步教学快照后仍保留。
        self.assertEqual(
            controller.state["breakpoints"][slide_plan["segment_id"]]["action_index"],
            3,
        )
        self.assertEqual(len(controller.state["dialogue"]), 1)
        self.assertEqual(controller.state["whiteboard"]["board_id"], "wb_1")
        self.assertEqual(
            controller.state["voice"]["position"]["request_id"], "tts_req_1"
        )

    def test_recovery_refresh_and_state_separation(self):
        ctx = self._setup_lesson()
        client = ctx["client"]
        lesson_id = ctx["lesson_id"]
        plans = ctx["plans"]
        slide_plan = plans[0]
        slide_scene = slide_plan["scene"]["id"]
        controller: ClassroomController = ctx["controller"]

        # 首轮 start 前刷新：pending start 复用同一 action_id。
        again = controller.reconcile(ctx["snapshot"])
        self.assertEqual(again["mode"], "start")
        pending = {"action_id": "start-id-1", "expected_version": 1}
        pending_reconcile = controller.reconcile(ctx["snapshot"], pending_action=pending)
        self.assertEqual(pending_reconcile["mode"], "start")
        self.assertEqual(pending_reconcile["reuse_action_id"], "start-id-1")

        start_events = self.turn(client, lesson_id, self.action("start", 1))
        start_snapshot = start_events[-1]["snapshot"]
        controller.apply_snapshot(start_snapshot)
        self._next_event(
            ctx,
            "playback.position_changed",
            {"scene_id": slide_scene, "action_index": 1, "reason": "play"},
        )
        self._next_event(
            ctx,
            "playback.breakpoint_saved",
            {
                "segment_id": slide_plan["segment_id"],
                "scene_id": slide_scene,
                "action_index": 4,
                "paused_reason": "question",
            },
        )
        self._next_event(
            ctx,
            "question.bypass_asked",
            {
                "classroom_chat_turn_id": "chat_turn_2",
                "scene_id": slide_scene,
                "selection": {"sceneId": slide_scene, "agents": []},
                "question": "这条关系怎么来的？",
                "answer_ref": "chat_fragment_2",
                "forward_to_turn": False,
            },
        )

        # 模拟刷新：课堂状态 JSON 持久化后恢复 + GET /state 对账。
        exported = json.loads(json.dumps(controller.export_state(), ensure_ascii=False))
        restored = ClassroomController(
            ctx["binding"], plans, snapshot=None, state=exported
        )
        state = self.state(client, lesson_id)
        reconciled = restored.reconcile(state)
        self.assertEqual(reconciled["mode"], "ready")
        self.assertEqual(reconciled["expected_version"], start_snapshot["version"])
        restore_cmd = reconciled["restore_breakpoint"]
        self.assertIsNotNone(restore_cmd)
        self.assertEqual(restore_cmd["type"], "classroom.restore_breakpoint")
        self.assertEqual(restore_cmd["payload"]["action_index"], 4)
        self.assertEqual(restore_cmd["payload"]["scene_id"], slide_scene)
        verdict = validate_bridge_message(restore_cmd, restored._context(restore_cmd))
        self.assertEqual(verdict["decision"], "accept", verdict)
        self.assertEqual(
            restored.state["browse_position"]["action_index"], 1
        )
        self.assertEqual(len(restored.state["dialogue"]), 1)

        # turn 进行中：只返回等待轮询，不重发动作、不生成新 action_id。
        in_progress = copy.deepcopy(state)
        in_progress["in_progress_turn_id"] = "t_running"
        waiting = restored.reconcile(in_progress)
        self.assertEqual(waiting["mode"], "wait")
        self.assertEqual(waiting["turn_id"], "t_running")
        self.assertEqual(waiting["poll_ms"], 1000)

        # 断线后结果未知：复用 pending action_id。
        retry = restored.reconcile(
            state, pending_action={"action_id": "act-1", "expected_version": 2}
        )
        self.assertEqual(retry["mode"], "retry_same_action")
        self.assertEqual(retry["action_id"], "act-1")
        self.assertEqual(retry["expected_version"], 2)

        # 断点版本失效时不再恢复旧断点（回退到失效/重新绑定路径）。
        restored.state["breakpoints"][slide_plan["segment_id"]]["scene_version"] = 0
        self.assertIsNone(restored.build_restore_breakpoint_command(state))
        stale_cmd = restored.state["breakpoints"][slide_plan["segment_id"]]
        stale_cmd["scene_version"] = slide_plan["scene_version"]
        stale_cmd["action_index"] = "invalid"
        self.assertIsNone(restored.reconcile(state)["restore_breakpoint"])
        stale_cmd["action_index"] = 4
        self.assertIsNotNone(restored.reconcile(state)["restore_breakpoint"])

        # 课堂状态不包含教学真相字段，且无旧阅读定时器/线程驱动。
        def _all_keys(obj: Any) -> set[str]:
            keys: set[str] = set()
            if isinstance(obj, dict):
                for key, value in obj.items():
                    keys.add(str(key))
                    keys |= _all_keys(value)
            elif isinstance(obj, list):
                for item in obj:
                    keys |= _all_keys(item)
            return keys

        forbidden_keys = {
            "mastery",
            "verdict",
            "timeline",
            "answer",
            "evidence",
            "kp_progress",
            "prompt",
        }
        self.assertFalse(_all_keys(exported) & forbidden_keys)
        self.assertNotIn("timeline", json.dumps(exported, ensure_ascii=False))
        source = (
            ROOT / "app" / "openmaic_classroom.py"
        ).read_text(encoding="utf-8")
        for forbidden in (
            "ReadingPace",
            "time.sleep",
            "setTimeout",
            "threading.Timer",
            "threading.Thread",
            "asyncio",
        ):
            self.assertNotIn(forbidden, source)

        # 恢复后再次同步快照不会丢课堂状态，也不会重复写学习证据。
        restored.apply_snapshot(state)
        self.assertEqual(restored.state["snapshot_version"], state["version"])
        self.assertEqual(restored.state["breakpoints"][slide_plan["segment_id"]]["action_index"], 4)
        with closing(sqlite3.connect(ctx["db"])) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 0)
        self.assertEqual(len(ctx["grader"].calls), 0)


if __name__ == "__main__":
    unittest.main()
