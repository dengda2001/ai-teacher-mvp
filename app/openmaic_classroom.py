"""MAIC-04 原生课堂网关：桥接命令生成、课堂事件路由、必答 gate 与状态分离。

纯内存控制器：不访问网络、不启动界面、不写教学数据库。教学权威始终是 Python
`/api/lessons`、`/turn`、`/state`；本模块只把权威快照映射为课堂命令、校验并路由
OpenMAIC 课堂事件，维护与教学进度分离的浏览位置/讲解断点/对话/白板/语音状态。
真实 OpenMAIC 页面渲染与桌面/移动验收由后续实跑补齐，本模块不替代页面证据。
"""
from __future__ import annotations

import copy
import uuid
from typing import Any

from app.openmaic_bridge import validate_bridge_message

BRIDGE_SCHEMA = "openmaic-bridge/1"
WIDGET_ACTION_TYPES = {
    "widget_highlight",
    "widget_setState",
    "widget_annotation",
    "widget_reveal",
}
FORMAL_SUBMIT_FIELDS = (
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
    if (
        isinstance(prompt, dict)
        and prompt.get("kind") == "question"
        and prompt.get("stage") in ("practice", "review")
    ):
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


def map_formal_submit(
    payload: dict[str, Any],
    snapshot: dict[str, Any],
    binding: dict[str, Any],
    *,
    action_id: str | None = None,
) -> dict[str, Any]:
    """把课堂正式提交映射为现有 `/turn` StudentAction（幂等仍靠 action_id+expected_version）。"""
    for field in FORMAL_SUBMIT_FIELDS:
        if not payload.get(field):
            raise ValueError(f"formal submit missing {field}")
    if str(payload["lesson_session_id"]) != str(binding["lesson_id"]):
        raise ValueError("lesson_session_id mismatch")
    prompt = snapshot.get("prompt") if isinstance(snapshot, dict) else None
    if not isinstance(prompt, dict) or prompt.get("kind") != "question":
        raise ValueError("formal submit requires a question prompt")
    actions = {
        str(action.get("id"))
        for action in (prompt.get("actions") or [])
        if isinstance(action, dict)
    }
    if "submit" not in actions:
        raise ValueError("submit is not allowed by current prompt actions")
    if str(payload["practice_kind"]) != str(prompt.get("stage")):
        raise ValueError("practice_kind mismatch")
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
        self.state = self._empty_state()
        if state is not None:
            self._load_state(state)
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
            "whiteboard": {},
            "voice": {"position": None, "ended_requests": []},
            "interaction": [],
            "widget_state": {},
            "audit": [],
            "errors": [],
            "pending_help": None,
            "pending_formal": [],
            "pending_gate_submits": [],
        }

    def _load_state(self, state: dict[str, Any]) -> None:
        defaults = self._empty_state()
        for key, value in state.items():
            defaults[key] = copy.deepcopy(value)
        self.state = defaults

    def export_state(self) -> dict[str, Any]:
        """导出可 JSON 序列化的课堂状态（不含教学真相/掌握证据）。"""
        return copy.deepcopy(self.state)

    # ------------------------------------------------------------ snapshot sync
    def apply_snapshot(self, snapshot: dict[str, Any]) -> None:
        """以后端快照更新教学版本/prompt/gate；不清除课堂浏览/断点/对话状态。"""
        self.snapshot = copy.deepcopy(snapshot)
        self.state["snapshot_version"] = int(snapshot.get("version") or 0)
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
        if not breakpoints:
            return None
        if segment_id is not None:
            breakpoint = breakpoints.get(str(segment_id))
            if not breakpoint:
                return None
        else:
            breakpoint = max(
                breakpoints.values(),
                key=lambda item: int(item.get("updated_seq") or 0),
            )
        scene_id = str(breakpoint.get("scene_id"))
        scene_version = int(breakpoint.get("scene_version") or 0)
        plan = self.plan_by_scene.get(scene_id)
        if plan is None or self.scene_versions.get(scene_id) != scene_version:
            return None
        action_index = int(breakpoint.get("action_index") or 0)
        actions = (plan.get("scene") or {}).get("actions") or []
        if action_index < 0 or action_index >= len(actions):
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
        if event_type == "interaction.widget_changed":
            if payload.get("widget_action") not in WIDGET_ACTION_TYPES:
                return self._reject_result("action_not_allowed")
        if event_type in ("playback.position_changed", "playback.breakpoint_saved"):
            scene_id = payload.get("scene_id") or binding.get("scene_id")
            if scene_id != binding.get("scene_id"):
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
        if event_type == "replay.requested":
            scene_id = str(payload.get("scene_id") or binding.get("scene_id"))
            plan = self.plan_by_scene.get(scene_id)
            if plan is None:
                return self._reject_result("bridge_version_mismatch")
            action_index = payload.get("action_index")
            actions = (plan.get("scene") or {}).get("actions") or []
            if (
                not isinstance(action_index, int)
                or isinstance(action_index, bool)
                or action_index < 0
                or action_index >= len(actions)
            ):
                return self._reject_result("bridge_version_mismatch")
        if event_type == "gate.submitted":
            if (
                not gate.get("locked")
                or payload.get("gate_id") != gate.get("gate_id")
                or "submit" not in (gate.get("allowed_actions") or [])
            ):
                return self._reject_result("bridge_gate_required")
            if str(payload.get("lesson_session_id", "")) not in ("", str(binding["lesson_id"])):
                return self._reject_result("bridge_binding_missing")
        if event_type == "formal.answer_submitted":
            if str(payload.get("lesson_session_id")) != str(binding["lesson_id"]):
                return self._reject_result("bridge_binding_missing")
            if not isinstance(prompt, dict) or payload.get("practice_kind") != prompt.get("stage"):
                return self._reject_result("action_not_allowed")
        if event_type == "question.help_requested":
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
        if snapshot is not None:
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
        self.state["last_classroom_seq"] = seq
        self.state["seen_event_ids"].append(str(message["message_id"]))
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
        if event_type == "playback.position_changed":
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
        elif event_type == "voice.position":
            self.state["voice"]["position"] = {
                "request_id": payload.get("request_id"),
                "segment_id": payload.get("segment_id"),
                "turn_id": payload.get("turn_id"),
                "audio_cursor_ms": payload.get("audio_cursor_ms"),
                "seq": seq,
            }
            outcome["effect"] = "classroom_voice"
        elif event_type == "voice.audio_ended":
            request_id = str(payload.get("request_id"))
            ended = self.state["voice"]["ended_requests"]
            if request_id in ended:
                outcome.update(
                    {
                        "effect": "classroom_voice",
                        "duplicate_effect": True,
                        "continue_trigger": False,
                    }
                )
            else:
                ended.append(request_id)
                outcome.update(
                    {
                        "effect": "classroom_voice",
                        "duplicate_effect": False,
                        "continue_trigger": True,
                    }
                )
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
        return outcome

    # ------------------------------------------------------------ recovery
    def reconcile(
        self,
        snapshot: dict[str, Any],
        *,
        pending_action: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """刷新/断线恢复：先对齐权威快照，再按模式决定下一步，保留课堂独立状态。"""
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
