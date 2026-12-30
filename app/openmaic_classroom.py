"""MAIC-04 原生课堂网关：桥接命令生成、课堂事件路由、必答 gate 与状态分离。

纯内存控制器：不访问网络、不启动界面、不写教学数据库。教学权威始终是 Python
`/api/lessons`、`/turn`、`/state`；本模块只把权威快照映射为课堂命令、校验并路由
OpenMAIC 课堂事件，维护与教学进度分离的浏览位置/讲解断点/对话/白板/语音状态。
真实 OpenMAIC 页面渲染与桌面/移动验收由后续实跑补齐，本模块不替代页面证据。
"""
from __future__ import annotations

import copy
import uuid
from threading import RLock
from typing import Any

from app.openmaic_assessment import GRADABLE_VERDICTS
from app.openmaic_bridge import DISCUSSION_EVENTS, validate_bridge_message

BRIDGE_SCHEMA = "openmaic-bridge/1"
WIDGET_ACTION_TYPES = {
    "widget_highlight",
    "widget_setState",
    "widget_annotation",
    "widget_reveal",
}
FORMAL_SUBMIT_FIELDS = (
    "prompt_id",
    "questionVersionId",
    "attemptId",
    "kpId",
    "lesson_session_id",
    "practice_kind",
)
DEFAULT_NOW_MS = 1_797_550_000_000


def derive_gate(snapshot: dict[str, Any] | None) -> dict[str, Any]:
    """从后端权威快照派生必答 gate；课堂不能本地解锁。"""
    prompt = snapshot.get("prompt") if isinstance(snapshot, dict) else None
    actions = (
        [
            str(action.get("id"))
            for action in (prompt.get("actions") or [])
            if isinstance(action, dict) and action.get("id")
        ]
        if isinstance(prompt, dict)
        else []
    )
    pending_feedback = (
        isinstance(prompt, dict)
        and prompt.get("kind") == "feedback"
        and prompt.get("verdict") not in GRADABLE_VERDICTS
    )
    if (
        isinstance(prompt, dict)
        and prompt.get("stage") in ("practice", "review")
        and (prompt.get("kind") == "question" or pending_feedback)
    ):
        if pending_feedback:
            actions = [action for action in actions if action in ("retry", "question")]
        return {
            "gate_id": f"gate:{prompt.get('prompt_id')}",
            "locked": True,
            "required_kind": (
                "required_practice"
                if prompt.get("stage") == "practice"
                else "required_review"
            ),
            "allowed_actions": actions,
        }
    return {
        "gate_id": None,
        "locked": False,
        "required_kind": None,
        "allowed_actions": actions,
    }


def _attempt_id(prompt: dict[str, Any]) -> str:
    # Current Python prompts rotate prompt_id after a hint, even on the same question.
    return prompt.get("attempt_id") or prompt.get("attemptId") or f"attempt:{prompt.get('prompt_id')}"


def _stale_prompt_fields(payload: dict[str, Any], snapshot: dict[str, Any]) -> bool:
    prompt = snapshot.get("prompt") or {}
    expected = {
        "prompt_id": prompt.get("prompt_id"),
        "stage_id": prompt.get("stage_id", prompt.get("stage")),
        "gate_id": derive_gate(snapshot)["gate_id"],
    }
    if prompt.get("kind") == "question":
        expected.update({
            "question_id": prompt.get("question_id"),
            "stage": prompt.get("stage"),
            "questionVersionId": prompt.get("question_id"),
            "kpId": prompt.get("kp_id"),
            "attemptId": _attempt_id(prompt),
            "practice_kind": prompt.get("stage"),
        })
    return any(key in payload and payload[key] != value for key, value in expected.items())


def _submission_error(
    payload: dict[str, Any], snapshot: dict[str, Any], binding: dict[str, Any]
) -> str | None:
    if any(not payload.get(field) for field in FORMAL_SUBMIT_FIELDS):
        return "bridge_binding_missing"
    if str(payload["lesson_session_id"]) != str(binding["lesson_id"]):
        return "bridge_binding_missing"
    gate = derive_gate(snapshot)
    prompt = snapshot.get("prompt") or {}
    if (
        not gate["locked"]
        or "submit" not in gate["allowed_actions"]
        or payload["practice_kind"] != prompt["stage"]
        or snapshot.get("status", "active") != "active"
        or snapshot.get("in_progress_turn_id")
    ):
        return "action_not_allowed"
    if (
        _stale_prompt_fields(payload, snapshot)
        or str(snapshot.get("lesson_id", binding["lesson_id"])) != str(binding["lesson_id"])
    ):
        return "bridge_version_mismatch"
    return None


def map_formal_submit(
    payload: dict[str, Any],
    snapshot: dict[str, Any],
    binding: dict[str, Any],
    *,
    action_id: str | None = None,
) -> dict[str, Any]:
    """把课堂正式提交映射为现有 `/turn` StudentAction（幂等仍靠 action_id+expected_version）。"""
    error = _submission_error(payload, snapshot, binding)
    if error:
        raise ValueError(error)
    action: dict[str, Any] = {
        "type": "submit",
        "action_id": action_id or str(uuid.uuid4()),
        "expected_version": int(snapshot["version"]),
        "input": copy.deepcopy(payload.get("input")),
    }
    if isinstance(payload.get("think_s"), (int, float)) and not isinstance(
        payload.get("think_s"), bool
    ):
        action["think_s"] = payload["think_s"]
    correlation = {field: payload[field] for field in FORMAL_SUBMIT_FIELDS}
    return {"action": action, "correlation": correlation}


class ClassroomController:
    """单个 lesson 的课堂网关；课堂状态与教学快照分离。"""

    def __init__(
        self,
        binding: dict[str, Any],
        plans: list[dict[str, Any]],
        *,
        snapshot: dict[str, Any] | None = None,
        state: dict[str, Any] | None = None,
    ) -> None:
        if not isinstance(plans, list) or not plans:
            raise ValueError("plans must be a non-empty list from MAIC-03")
        self._lock = RLock()
        self.binding = copy.deepcopy(binding)
        self.plans = copy.deepcopy(plans)
        self.plan_by_scene: dict[str, dict[str, Any]] = {}
        self.scene_versions: dict[str, int] = {}
        for plan in self.plans:
            scene = plan.get("scene") or {}
            scene_id = scene.get("id")
            if not scene_id:
                raise ValueError("plan scene.id is required")
            self.plan_by_scene[str(scene_id)] = plan
            self.scene_versions[str(scene_id)] = int(plan.get("scene_version") or 0)
        self.snapshot: dict[str, Any] | None = None
        # Restored cursors are for display only. Live playback needs a fresh position.
        self._active_voice: tuple[str, str, str] | None = None
        self.state = self._empty_state()
        self._restore_state = copy.deepcopy(state)
        if snapshot is not None:
            self.apply_snapshot(snapshot)

    @staticmethod
    def _empty_state() -> dict[str, Any]:
        return {
            "last_classroom_seq": 0,
            "seen_event_ids": [],
            "applied_commands": {},
            "snapshot_version": 0,
            "lesson_status": "active",
            "in_progress_turn_id": None,
            "gate": derive_gate(None),
            "active_scene_id": None,
            "browse_position": None,
            "breakpoints": {},
            "dialogue": [],
            "conversation": None,
            "whiteboard": {},
            "voice": {"position": None, "ended_requests": []},
            "interaction": [],
            "cues": {},
            "waitState": None,
            "branch": None,
            "branch_parent": None,
            "widget_state": {},
            "audit": [],
            "errors": [],
            "pending_help": None,
            "pending_formal": [],
            "pending_gate_submits": [],
        }

    def _restore_key(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        prompt = snapshot.get("prompt") or {}
        return {
            "binding": {
                key: self.binding[key]
                for key in ("tenant_id", "student_id", "lesson_id", "plan_version_id",
                            "course_id", "course_version")
            },
            "assignment_revision": self.binding.get("assignment_revision"),
            "scenes": dict(self.scene_versions),
            "version": snapshot["version"],
            "prompt_id": prompt.get("prompt_id"),
            "question_id": prompt.get("question_id"),
            "stage": prompt.get("stage"),
            "stage_id": prompt.get("stage_id"),
            "attempt_id": prompt.get("attempt_id") or prompt.get("attemptId"),
            "kp_id": prompt.get("kp_id"),
        }

    def export_state(self) -> dict[str, Any]:
        """导出可 JSON 序列化的课堂状态（不含教学真相/掌握证据）。"""
        with self._lock:
            state = copy.deepcopy(self.state)
            if self.snapshot is not None:
                state["restore_key"] = self._restore_key(self.snapshot)
            return state

    # ------------------------------------------------------------ snapshot sync
    def _snapshot_error(self, snapshot: dict[str, Any]) -> str | None:
        lesson = self.binding["lesson_id"]
        if str(snapshot.get("lesson_id", lesson)) != str(lesson):
            return "bridge_identity_mismatch"
        if snapshot["version"] < self.state["snapshot_version"]:
            return "bridge_version_mismatch"
        return None

    def apply_snapshot(self, snapshot: dict[str, Any]) -> None:
        """仅在首次对账时加载与当前课次、场景及题目一致的缓存。"""
        with self._lock:
            error = self._snapshot_error(snapshot)
            if error:
                raise ValueError(error)
            if self.snapshot and self._restore_key(self.snapshot) != self._restore_key(snapshot):
                self.state.update(waitState=None, branch=None, branch_parent=None)
            saved = self._restore_state
            self._restore_state = None
            if saved and saved.get("restore_key") == self._restore_key(snapshot):
                for key in self.state:
                    if key in saved:
                        self.state[key] = saved[key]
            if (
                self.snapshot is None
                or self._restore_key(self.snapshot) != self._restore_key(snapshot)
                or snapshot.get("in_progress_turn_id")
                or derive_gate(snapshot)["locked"]
            ):
                self._active_voice = None
            self.snapshot = copy.deepcopy(snapshot)
            self.state["snapshot_version"] = int(snapshot["version"])
            self.state["lesson_status"] = str(snapshot.get("status") or "active")
            self.state["in_progress_turn_id"] = snapshot.get("in_progress_turn_id")
            self.state["gate"] = derive_gate(snapshot)

    def _current_plan(self) -> dict[str, Any]:
        active = self.state.get("active_scene_id")
        if active and active in self.plan_by_scene:
            return self.plan_by_scene[active]
        prompt = (self.snapshot or {}).get("prompt") or {}
        kp_id = prompt.get("kp_id")
        if kp_id:
            for plan in self.plans:
                if plan.get("kp_id") == kp_id:
                    return plan
        return self.plans[0]

    def _plan_for_prompt(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        prompt = snapshot.get("prompt") or {}
        current_kp = (snapshot.get("progress") or {}).get("current_kp_id")
        for candidate in (prompt.get("kp_id"), current_kp):
            if not candidate:
                continue
            for plan in self.plans:
                if plan.get("kp_id") == candidate:
                    return plan
        return self._current_plan()

    def _binding_for(
        self,
        plan: dict[str, Any],
        *,
        action_index: int = 0,
        scene_id: str | None = None,
        scene_version: int | None = None,
    ) -> dict[str, Any]:
        scene = plan.get("scene") or {}
        sid = scene_id or str(scene.get("id"))
        version = (
            scene_version
            if scene_version is not None
            else self.scene_versions.get(str(sid), int(plan.get("scene_version") or 0))
        )
        return {
            "tenant_id": str(self.binding["tenant_id"]),
            "student_id": str(self.binding["student_id"]),
            "lesson_id": str(self.binding["lesson_id"]),
            "lesson_session_version": int(self.state["snapshot_version"]),
            "plan_version_id": int(self.binding["plan_version_id"]),
            "kp_id": str(plan.get("kp_id") or self.binding.get("kp_id", "kp_1")),
            "segment_id": str(plan.get("segment_id")),
            "course_id": str(self.binding["course_id"]),
            "course_version": int(self.binding["course_version"]),
            "scene_id": str(sid),
            "scene_version": int(version),
            "action_index": int(action_index),
        }

    def _context(self, message: dict[str, Any]) -> dict[str, Any]:
        snapshot = self.snapshot or {}
        gate = self.state.get("gate") or derive_gate(snapshot)
        prompt_actions = gate.get("allowed_actions") or []
        return {
            "runtime_available": bool(self.binding.get("runtime_available", True)),
            "auth_tenant_id": str(self.binding["tenant_id"]),
            "auth_student_id": str(self.binding["student_id"]),
            "lesson_id": str(self.binding["lesson_id"]),
            "lesson_status": str(snapshot.get("status") or "active"),
            "lesson_session_version": int(self.state["snapshot_version"]),
            "plan_version_id": int(self.binding["plan_version_id"]),
            "course_id": str(self.binding["course_id"]),
            "course_version": int(self.binding["course_version"]),
            "scene_versions": dict(self.scene_versions),
            "last_applied_classroom_seq": int(self.state["last_classroom_seq"]),
            "seen_event_ids": list(self.state["seen_event_ids"]),
            "applied_commands": dict(self.state["applied_commands"]),
            "gate_permitted": bool(gate.get("locked") and "submit" in prompt_actions),
            "prompt_actions": list(prompt_actions),
        }

    # ------------------------------------------------------------ commands
    def _base_command(
        self,
        plan: dict[str, Any],
        *,
        message_id: str,
        command_type: str,
        payload: dict[str, Any],
        action_index: int = 0,
        correlation_id: str | None = None,
        now_ms: int = DEFAULT_NOW_MS,
    ) -> dict[str, Any]:
        snapshot = self.snapshot or {}
        return {
            "schema_version": BRIDGE_SCHEMA,
            "message_kind": "command",
            "message_id": message_id,
            "type": command_type,
            "source": "bff",
            "target": "openmaic_classroom",
            "actor": {
                "tenant_id": str(self.binding["tenant_id"]),
                "student_id": str(self.binding["student_id"]),
                "role": "bridge_service",
            },
            "correlation_id": correlation_id
            or f"corr:{self.binding['lesson_id']}:{snapshot.get('version')}",
            "occurred_at_ms": int(now_ms),
            "binding": self._binding_for(plan, action_index=action_index),
            "expected_lesson_session_version": int(snapshot.get("version") or 0),
            "payload": payload,
        }

    def build_sync_command(
        self,
        snapshot: dict[str, Any],
        *,
        now_ms: int = DEFAULT_NOW_MS,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        self.apply_snapshot(snapshot)
        plan = self._plan_for_prompt(snapshot)
        prompt = snapshot.get("prompt")
        prompt_id = prompt.get("prompt_id") if isinstance(prompt, dict) else None
        progress = snapshot.get("progress") or {}
        payload = {
            "snapshot_version": int(snapshot["version"]),
            "prompt": copy.deepcopy(prompt),
            "deadlines": copy.deepcopy(snapshot.get("deadlines") or []),
            "progress_summary": {
                "current_kp_id": progress.get("current_kp_id"),
                "chapter_complete": progress.get("chapter_complete"),
                "kps": [
                    {
                        "id": kp.get("id"),
                        "status": kp.get("status"),
                        "mastery": kp.get("mastery"),
                        "threshold": kp.get("threshold"),
                        "assessment_mode": kp.get("assessment_mode"),
                    }
                    for kp in (progress.get("kps") or [])
                    if isinstance(kp, dict)
                ],
            },
            "in_progress_turn_id": snapshot.get("in_progress_turn_id"),
            "gate": copy.deepcopy(self.state["gate"]),
            "plan_version_id": int(self.binding["plan_version_id"]),
        }
        if self.state["gate"]["locked"] and prompt_id:
            payload["attemptId"] = _attempt_id(prompt)
        return self._base_command(
            plan,
            message_id=f"cmd_sync:{self.binding['lesson_id']}:{snapshot['version']}:{prompt_id or 'none'}",
            command_type="classroom.sync_snapshot",
            payload=payload,
            correlation_id=correlation_id,
            now_ms=now_ms,
        )

    def build_play_segment_command(
        self,
        snapshot: dict[str, Any],
        plan: dict[str, Any],
        *,
        action_index: int = 0,
        message_id: str | None = None,
        now_ms: int = DEFAULT_NOW_MS,
        correlation_id: str | None = None,
    ) -> dict[str, Any]:
        self.apply_snapshot(snapshot)
        scene = plan.get("scene") or {}
        scene_id = str(scene.get("id"))
        if scene_id not in self.plan_by_scene:
            raise ValueError("plan scene is not part of this classroom")
        actions = scene.get("actions") or []
        if not isinstance(action_index, int) or action_index < 0 or action_index >= len(actions):
            raise ValueError("action_index out of range")
        prompt = snapshot.get("prompt")
        prompt_id = prompt.get("prompt_id") if isinstance(prompt, dict) else None
        payload = {
            "segment_index": plan.get("segment_index"),
            "segment_total": plan.get("segment_total"),
            "scene_id": scene_id,
            "action_index": int(action_index),
            "expected_prompt_id": prompt_id,
        }
        return self._base_command(
            plan,
            message_id=message_id
            or f"cmd_play:{self.binding['lesson_id']}:{plan.get('segment_id')}:{snapshot['version']}:{action_index}",
            command_type="classroom.play_segment",
            payload=payload,
            action_index=action_index,
            correlation_id=correlation_id,
            now_ms=now_ms,
        )

    def build_restore_breakpoint_command(
        self,
        snapshot: dict[str, Any],
        *,
        segment_id: str | None = None,
        now_ms: int = DEFAULT_NOW_MS,
        correlation_id: str | None = None,
    ) -> dict[str, Any] | None:
        self.apply_snapshot(snapshot)
        breakpoints = self.state.get("breakpoints") or {}
        if not isinstance(breakpoints, dict) or not breakpoints:
            return None
        if any(
            not isinstance(item, dict)
            or key != item.get("segment_id")
            or type(item.get("updated_seq")) is not int
            for key, item in breakpoints.items()
        ):
            return None
        if segment_id is not None:
            breakpoint = breakpoints.get(str(segment_id))
            if not breakpoint:
                return None
        else:
            breakpoint = max(
                breakpoints.values(),
                key=lambda item: item["updated_seq"],
            )
        scene_id = str(breakpoint.get("scene_id"))
        scene_version = breakpoint.get("scene_version")
        plan = self.plan_by_scene.get(scene_id)
        if (
            plan is None
            or type(scene_version) is not int
            or self.scene_versions.get(scene_id) != scene_version
            or str(plan.get("segment_id")) != breakpoint.get("segment_id")
            or _stale_prompt_fields(breakpoint, snapshot)
        ):
            return None
        action_index = breakpoint.get("action_index")
        actions = (plan.get("scene") or {}).get("actions") or []
        if type(action_index) is not int or not 0 <= action_index < len(actions):
            return None
        payload = {
            "segment_id": str(breakpoint.get("segment_id")),
            "scene_id": scene_id,
            "scene_version": scene_version,
            "action_index": action_index,
            "paused_reason": breakpoint.get("paused_reason"),
        }
        return self._base_command(
            plan,
            message_id=f"cmd_restore:{self.binding['lesson_id']}:{payload['segment_id']}:{snapshot['version']}",
            command_type="classroom.restore_breakpoint",
            payload=payload,
            action_index=action_index,
            correlation_id=correlation_id,
            now_ms=now_ms,
        )

    def build_set_gate_command(
        self,
        snapshot: dict[str, Any],
        *,
        gate_permitted: bool = False,
        now_ms: int = DEFAULT_NOW_MS,
    ) -> dict[str, Any]:
        self.apply_snapshot(snapshot)
        plan = self._plan_for_prompt(snapshot)
        gate = derive_gate(snapshot)
        payload = {
            "gate_id": gate.get("gate_id"),
            "required_kind": gate.get("required_kind"),
            "allowed_actions": list(gate.get("allowed_actions") or []),
            "locked": bool(gate.get("locked")) or not gate_permitted,
        }
        return self._base_command(
            plan,
            message_id=f"cmd_gate:{self.binding['lesson_id']}:{snapshot['version']}:{gate.get('gate_id') or 'none'}",
            command_type="classroom.set_required_gate",
            payload=payload,
            now_ms=now_ms,
        )

    # ------------------------------------------------------------ events
    def make_event(
        self,
        event_type: str,
        payload: dict[str, Any],
        *,
        classroom_seq: int | None = None,
        message_id: str | None = None,
        correlation_id: str | None = None,
        now_ms: int = DEFAULT_NOW_MS,
        actor_role: str = "student",
        actor_overrides: dict[str, Any] | None = None,
        binding_overrides: dict[str, Any] | None = None,
        plan: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        current = plan or self._current_plan()
        seq = (
            int(classroom_seq)
            if classroom_seq is not None
            else int(self.state["last_classroom_seq"]) + 1
        )
        actor = {
            "tenant_id": str(self.binding["tenant_id"]),
            "student_id": str(self.binding["student_id"]),
            "role": actor_role,
        }
        if actor_overrides:
            actor.update(actor_overrides)
        binding = self._binding_for(current)
        if binding_overrides:
            binding.update(binding_overrides)
        return {
            "schema_version": BRIDGE_SCHEMA,
            "message_kind": "event",
            "message_id": message_id
            or f"evt:{event_type}:{self.binding['lesson_id']}:{seq}",
            "type": event_type,
            "source": "openmaic_classroom",
            "target": "bff",
            "actor": actor,
            "correlation_id": correlation_id
            or f"corr:{self.binding['lesson_id']}:{self.state['snapshot_version']}",
            "occurred_at_ms": int(now_ms),
            "binding": binding,
            "classroom_seq": seq,
            "payload": payload,
        }

    def _reject_result(self, code: str, *, retryable: bool = False) -> dict[str, Any]:
        return {
            "accepted": False,
            "decision": "reject",
            "code": code,
            "retryable": retryable,
            "duplicate": False,
            "teaching_changed": False,
        }

    def _precheck_event(
        self, message: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Generic 信封校验之外的课堂事件语义检查；返回拒绝结果或 None。"""
        event_type = message.get("type")
        payload = message.get("payload") or {}
        binding = message.get("binding") or {}
        snapshot = self.snapshot or {}
        gate = derive_gate(snapshot)
        prompt = snapshot.get("prompt") if isinstance(snapshot.get("prompt"), dict) else {}
        conversation = self.state["conversation"]
        wait = self.state["waitState"]
        if wait and event_type not in ("interaction.branch", "classroom.error"):
            if (event_type != "playback.breakpoint_saved" or binding["scene_id"] != wait["sceneId"]
                    or payload.get("action_index") != wait["action_index"]):
                return self._reject_result("bridge_wait_required")
        if event_type in DISCUSSION_EVENTS:
            responder = str(self.binding["student_id"])
            if event_type in ("discussion.start", "interrupt.start"):
                if conversation or (event_type == "discussion.start" and gate["locked"]):
                    return self._reject_result("bridge_gate_required")
                if str(payload.get("responder_id", responder)) != responder:
                    return self._reject_result("bridge_identity_mismatch")
            elif not conversation:
                return self._reject_result("action_not_allowed")
            elif event_type == "discussion.skip" and conversation["mode"] != "discussion":
                return self._reject_result("action_not_allowed")
            elif event_type.startswith("follow_up."):
                if str(payload.get("responder_id")) != conversation["responder_id"]:
                    return self._reject_result("bridge_identity_mismatch")
                if (event_type == "follow_up.answer") != conversation["awaiting_answer"]:
                    return self._reject_result("action_not_allowed")
                if not isinstance(payload.get("text"), str) or not payload["text"].strip():
                    return self._reject_result("bridge_binding_missing")
        elif conversation and event_type.startswith(("page.", "playback.", "voice.", "replay.", "interaction.")):
            return self._reject_result("action_not_allowed")
        if event_type == "question.bypass_asked" and gate["locked"]:
            return self._reject_result("bridge_gate_required")
        if event_type not in ("gate.submitted", "formal.answer_submitted") and _stale_prompt_fields(payload, snapshot):
            return self._reject_result("bridge_version_mismatch")
        if event_type == "interaction.cue_user":
            from app.openmaic_cue import check_cue
            error = "bridge_gate_required" if gate["locked"] else check_cue(self, binding, payload)
            if error:
                return self._reject_result(error)
        if event_type == "interaction.widget_changed":
            action = payload.get("widget_action")
            if not isinstance(action, str) or action not in WIDGET_ACTION_TYPES:
                return self._reject_result("action_not_allowed")
        if event_type in (
            "playback.position_changed", "playback.breakpoint_saved",
            "playback.action_executed", "replay.requested",
        ):
            scene_id = binding["scene_id"]
            plan = self.plan_by_scene.get(str(scene_id))
            if (
                not plan
                or payload.get("scene_id", scene_id) != scene_id
                or payload.get("scene_version", binding["scene_version"]) != binding["scene_version"]
                or payload.get("segment_id", binding["segment_id"]) != binding["segment_id"]
                or binding["segment_id"] != str(plan["segment_id"])
                or binding["kp_id"] != str(plan["kp_id"])
            ):
                return self._reject_result("bridge_version_mismatch")
            actions = plan["scene"].get("actions") or []
            for index in (binding["action_index"], payload.get("action_index")):
                if type(index) is not int or not 0 <= index < len(actions):
                    return self._reject_result("bridge_version_mismatch")
        if event_type == "page.switch_requested":
            target_scene = str(payload.get("target_scene_id") or "")
            target_version = payload.get("target_scene_version")
            if target_scene not in self.scene_versions:
                return self._reject_result("bridge_version_mismatch")
            if target_version != self.scene_versions[target_scene]:
                return self._reject_result("bridge_version_mismatch")
            if gate.get("locked"):
                return self._reject_result("bridge_gate_required")
        if event_type == "gate.submitted":
            if (
                not gate.get("locked")
                or payload.get("gate_id") != gate.get("gate_id")
                or "submit" not in (gate.get("allowed_actions") or [])
            ):
                return self._reject_result("bridge_gate_required")
            payload = {"prompt_id": prompt.get("prompt_id"), "practice_kind": prompt.get("stage"), **payload}
        if event_type in ("formal.answer_submitted", "gate.submitted"):
            error = _submission_error(payload, snapshot, binding)
            if error:
                return self._reject_result(error)
        if event_type == "question.help_requested":
            if payload.get("prompt_id") != prompt.get("prompt_id") or (
                gate["locked"] and (
                    payload.get("question_id") != prompt.get("question_id")
                    or payload.get("stage") != prompt.get("stage")
                )
            ):
                return self._reject_result("bridge_version_mismatch")
            actions = gate.get("allowed_actions") or []
            if "hint" not in actions and "question" not in actions:
                return self._reject_result("action_not_allowed")
        return None

    def handle_event(
        self,
        message: dict[str, Any],
        snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """校验并路由一条课堂事件；被拒事件不产生任何状态副作用。"""
        with self._lock:
            return self._handle_event(message, snapshot)

    def _handle_event(
        self, message: dict[str, Any], snapshot: dict[str, Any] | None
    ) -> dict[str, Any]:
        if (
            not isinstance(message, dict)
            or message.get("message_kind") != "event"
            or not isinstance(message.get("type"), str)
            or not isinstance(message.get("message_id"), str)
            or not message["message_id"].strip()
            or type(message.get("classroom_seq")) is not int
        ):
            return self._reject_result("bridge_binding_missing")
        if snapshot is not None:
            error = self._snapshot_error(snapshot)
            if error:
                return self._reject_result(error)
            self.apply_snapshot(snapshot)
        if self.snapshot is None:
            raise ValueError("snapshot is required before handling classroom events")
        ctx = self._context(message)
        verdict = validate_bridge_message(message, ctx)
        if verdict["decision"] == "reject":
            return {
                **self._reject_result(
                    verdict["code"], retryable=bool(verdict.get("retryable"))
                ),
                "decision": "reject",
            }
        if verdict["decision"] == "accept_duplicate":
            return {
                "accepted": True,
                "decision": "accept_duplicate",
                "code": "ok",
                "retryable": False,
                "duplicate": True,
                "teaching_changed": False,
                "effect": "none",
            }
        precheck = self._precheck_event(message)
        if precheck is not None:
            return precheck
        event_type = str(message["type"])
        payload = message.get("payload") or {}
        binding = message.get("binding") or {}
        seq = int(message["classroom_seq"])
        snapshot = self.snapshot or {}
        gate = derive_gate(snapshot)
        outcome: dict[str, Any] = {
            "accepted": True,
            "decision": "accept",
            "code": "ok",
            "retryable": False,
            "duplicate": False,
            "effect": "none",
            "teaching_changed": False,
        }
        if event_type in ("replay.requested", "page.switch_requested", "playback.breakpoint_saved"):
            self._active_voice = None
        if event_type in DISCUSSION_EVENTS:
            self._active_voice = None
            if event_type in ("discussion.start", "interrupt.start"):
                self.state["conversation"] = {
                    "mode": event_type.split(".")[0],
                    "responder_id": str(self.binding["student_id"]),
                    "awaiting_answer": False,
                    "resume": self.build_restore_breakpoint_command(snapshot),
                }
            elif event_type.startswith("follow_up."):
                self.state["conversation"].update(
                    mode="follow_up", awaiting_answer=event_type == "follow_up.ask"
                )
            else:
                outcome["restore"] = self.state["conversation"]["resume"]
                self.state["conversation"] = None
            self.state["dialogue"].append({"kind": event_type, "seq": seq, "text": payload.get("text")})
            outcome.update(effect="classroom_dialogue", call_turn=False)
        elif event_type == "playback.position_changed":
            self.state["browse_position"] = {
                "scene_id": str(payload.get("scene_id") or binding["scene_id"]),
                "action_index": int(payload.get("action_index") or 0),
                "reason": payload.get("reason"),
                "updated_seq": seq,
            }
            outcome["effect"] = "classroom_position"
        elif event_type == "playback.breakpoint_saved":
            segment_id = str(payload.get("segment_id") or binding["segment_id"])
            self.state["breakpoints"][segment_id] = {
                "segment_id": segment_id,
                "scene_id": str(binding["scene_id"]),
                "scene_version": int(binding["scene_version"]),
                "action_index": int(payload.get("action_index") or 0),
                "paused_reason": payload.get("paused_reason"),
                "updated_seq": seq,
            }
            outcome["effect"] = "classroom_breakpoint"
        elif event_type == "playback.action_executed":
            self.state["audit"].append(
                {
                    "action_type": payload.get("action_type"),
                    "action_index": payload.get("action_index"),
                    "target_ids": copy.deepcopy(payload.get("target_ids") or []),
                    "seq": seq,
                }
            )
            outcome["effect"] = "classroom_audit"
        elif event_type == "interaction.branch":
            from app.openmaic_branch import handle_branch
            if error := handle_branch(self, message):
                return self._reject_result(error)
            self._active_voice = None
            outcome["effect"] = "branch"
        elif event_type == "interaction.cue_user":
            from app.openmaic_cue import record_cue
            outcome["duplicate"] = record_cue(self.state, payload, seq)
            outcome["effect"] = "none" if outcome["duplicate"] else "cue_user"
        elif event_type == "interaction.widget_changed":
            self.state["interaction"].append(
                {
                    "widget_action": payload.get("widget_action"),
                    "target_ids": copy.deepcopy(payload.get("target_ids") or []),
                    "variables": copy.deepcopy(payload.get("variables") or {}),
                    "state_hash": payload.get("state_hash"),
                    "seq": seq,
                }
            )
            variables = payload.get("variables")
            if isinstance(variables, dict):
                self.state["widget_state"].update(copy.deepcopy(variables))
            outcome["effect"] = "classroom_interaction"
        elif event_type == "question.bypass_asked":
            self.state["dialogue"].append(
                {
                    "kind": "bypass",
                    "classroom_chat_turn_id": payload.get("classroom_chat_turn_id"),
                    "scene_id": binding["scene_id"],
                    "question": payload.get("question"),
                    "answer_ref": payload.get("answer_ref"),
                    "seq": seq,
                }
            )
            outcome.update(
                {
                    "effect": "classroom_bypass",
                    "route": "bypass_recorded",
                    "call_turn": False,
                    "student_action": None,
                    "direct_answer": True,
                    "forwarded_to_turn": False,
                }
            )
        elif event_type == "question.help_requested":
            actions = gate.get("allowed_actions") or []
            if "hint" in actions:
                route, suggested = "backend_hint", "hint"
            else:
                route, suggested = "backend_question", "question"
            self.state["pending_help"] = {
                "text": payload.get("text"),
                "prompt_id": payload.get("prompt_id"),
                "question_id": payload.get("question_id"),
                "stage": payload.get("stage"),
                "suggested_action_type": suggested,
                "seq": seq,
            }
            outcome.update(
                {
                    "effect": "classroom_route",
                    "route": route,
                    "suggested_action_type": suggested,
                    "call_turn": False,
                    "direct_answer": False,
                    "requires_backend_action": True,
                }
            )
        elif event_type == "whiteboard.updated":
            self.state["whiteboard"] = {
                "board_id": payload.get("board_id"),
                "revision": payload.get("revision"),
                "content_ref": payload.get("content_ref"),
                "seq": seq,
            }
            outcome["effect"] = "classroom_whiteboard"
        elif event_type in ("voice.position", "voice.audio_ended"):
            plan = self._current_plan()
            ids = (payload.get("request_id"), payload.get("segment_id"), payload.get("turn_id"))
            request_id, segment_id, turn_id = ids
            ended = self.state["voice"]["ended_requests"]
            duplicate = request_id in ended
            current = (
                all(isinstance(value, str) and value.strip() for value in ids)
                and segment_id == binding["segment_id"] == str(plan["segment_id"])
                and binding["scene_id"] == plan["scene"]["id"]
                and binding["kp_id"] == str(plan["kp_id"])
                and not gate["locked"]
                and not snapshot.get("in_progress_turn_id")
                and "continue" in gate["allowed_actions"]
                and not duplicate
            )
            outcome["effect"] = "classroom_voice"
            if event_type == "voice.position":
                if current:
                    self._active_voice = ids
                    self.state["voice"]["position"] = {
                        "request_id": request_id,
                        "segment_id": segment_id,
                        "turn_id": turn_id,
                        "audio_cursor_ms": payload.get("audio_cursor_ms"),
                        "seq": seq,
                    }
            else:
                trigger = current and self._active_voice == ids
                if trigger:
                    ended.append(request_id)
                    self._active_voice = None
                outcome.update(duplicate_effect=duplicate, continue_trigger=trigger)
        elif event_type == "replay.requested":
            self.state["browse_position"] = {
                "scene_id": str(payload.get("scene_id") or binding["scene_id"]),
                "action_index": int(payload.get("action_index") or 0),
                "reason": "replay",
                "updated_seq": seq,
            }
            outcome.update(
                {
                    "effect": "classroom_position",
                    "gate_stayed_locked": bool(gate.get("locked")),
                }
            )
        elif event_type == "page.switch_requested":
            target_scene = str(payload.get("target_scene_id"))
            self.state["browse_position"] = {
                "scene_id": target_scene,
                "action_index": 0,
                "reason": "page_switch",
                "updated_seq": seq,
            }
            self.state["active_scene_id"] = target_scene
            outcome["effect"] = "classroom_position"
        elif event_type == "gate.submitted":
            self.state["pending_gate_submits"].append(
                {
                    "gate_id": payload.get("gate_id"),
                    "questionVersionId": payload.get("questionVersionId"),
                    "attemptId": payload.get("attemptId"),
                    "lesson_session_id": payload.get("lesson_session_id"),
                    "kpId": payload.get("kpId"),
                    "response": copy.deepcopy(payload.get("response")),
                    "seq": seq,
                }
            )
            outcome.update(
                {
                    "effect": "classroom_route",
                    "route": "backend_gate_submit",
                    "call_turn": False,
                    "requires_backend": True,
                    "gate_still_locked": bool(derive_gate(snapshot).get("locked")),
                }
            )
        elif event_type == "formal.answer_submitted":
            self.state["pending_formal"].append(
                {
                    "payload": copy.deepcopy(payload),
                    "seq": seq,
                }
            )
            outcome.update(
                {
                    "effect": "classroom_route",
                    "route": "backend_formal_submit",
                    "call_turn": False,
                    "requires_backend": True,
                    "correlation": {
                        field: payload.get(field) for field in FORMAL_SUBMIT_FIELDS
                    },
                }
            )
        elif event_type == "classroom.error":
            self.state["errors"].append(
                {
                    "error_code": payload.get("error_code"),
                    "message": payload.get("message"),
                    "retryable": payload.get("retryable"),
                    "location": payload.get("location"),
                    "seq": seq,
                }
            )
            outcome.update(
                {
                    "effect": "classroom_error",
                    "route": "fallback",
                    "fallback": "native_openmaic_entry",
                    "call_turn": False,
                }
            )
        self.state["last_classroom_seq"] = seq
        self.state["seen_event_ids"].append(message["message_id"])
        return outcome

    # ------------------------------------------------------------ recovery
    def reconcile(
        self,
        snapshot: dict[str, Any],
        *,
        pending_action: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """刷新/断线恢复：先对齐权威快照，再按模式决定下一步，保留课堂独立状态。"""
        with self._lock:
            error = self._snapshot_error(snapshot)
            if error:
                return {"mode": "reject", "code": error}
            if pending_action and (
                pending_action.get("expected_version", snapshot["version"]) != snapshot["version"]
                or _stale_prompt_fields(pending_action, snapshot)
            ):
                return {"mode": "reject", "code": "bridge_version_mismatch"}
            return self._reconcile(snapshot, pending_action)

    def _reconcile(
        self, snapshot: dict[str, Any], pending_action: dict[str, Any] | None
    ) -> dict[str, Any]:
        self.apply_snapshot(snapshot)
        if snapshot.get("status") != "active":
            return {"mode": "read_only", "status": snapshot.get("status")}
        if snapshot.get("in_progress_turn_id"):
            return {
                "mode": "wait",
                "turn_id": snapshot.get("in_progress_turn_id"),
                "poll_ms": 1000,
            }
        prompt = snapshot.get("prompt")
        if prompt is None:
            return {
                "mode": "start",
                "action_type": "start",
                "expected_version": int(snapshot["version"]),
                "reuse_action_id": (
                    pending_action.get("action_id") if pending_action else None
                ),
            }
        restore = self.build_restore_breakpoint_command(snapshot)
        if pending_action:
            return {
                "mode": "retry_same_action",
                "action_id": pending_action.get("action_id"),
                "expected_version": pending_action.get(
                    "expected_version", int(snapshot["version"])
                ),
                "restore_breakpoint": restore,
            }
        return {
            "mode": "ready",
            "expected_version": int(snapshot["version"]),
            "restore_breakpoint": restore,
            "gate": copy.deepcopy(self.state["gate"]),
        }
