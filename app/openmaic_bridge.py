"""OpenMAIC 教学桥接消息的可执行参考校验器（MAIC-02 契约，MAIC-04 落地复用）。

按 docs/openmaic-bridge-contract.md 第 3–8 节解释一条命令/事件：
信封字段、身份/归属、计划/课程/场景版本、gate、幂等与顺序。纯函数，不访问网络/数据库。
"""
from __future__ import annotations

import json
from typing import Any


SCHEMA_VERSION = "openmaic-bridge/1"

COMMAND_TYPES = {
    "classroom.sync_snapshot",
    "classroom.play_segment",
    "classroom.restore_breakpoint",
    "classroom.set_required_gate",
    "classroom.revoke_binding",
    "classroom.present_native_error",
}
DISCUSSION_EVENTS = {
    "discussion.start", "discussion.skip", "interrupt.start", "follow_up.ask",
    "follow_up.answer", "discussion.end", "discussion.timeout",
}
EVENT_TYPES = {
    *DISCUSSION_EVENTS,
    "playback.position_changed",
    "playback.breakpoint_saved",
    "playback.action_executed",
    "interaction.widget_changed",
    "interaction.cue_user",
    "interaction.branch",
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
    # ctx 可提供多场景版本表 scene_versions（课堂内多 scene 切换），
    # 否则使用单场景 ctx["scene_id"]/ctx["scene_version"]。
    if "scene_versions" in ctx:
        expected_scene_version = ctx["scene_versions"].get(str(binding["scene_id"]))
        scene_matches = (
            expected_scene_version is not None
            and binding["scene_version"] == expected_scene_version
        )
    else:
        scene_matches = (
            binding["scene_id"] == ctx["scene_id"]
            and binding["scene_version"] == ctx["scene_version"]
        )
    if not scene_matches:
        return _reject("bridge_version_mismatch")
    if (
        binding["plan_version_id"] != ctx["plan_version_id"]
        or binding["course_id"] != ctx["course_id"]
        or binding["course_version"] != ctx["course_version"]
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

