"""Authenticated single-lesson projection of an explicitly enabled MAIC rollout."""
import json
import os
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from api import errors
from api.view import kp_ext
from app.openmaic_source_choice import public_plans
from app.openmaic_assessment import AssessmentError, feedback_presentation, next_hint_request
from app.openmaic_authoring import Slot, _digest, _json
from app.openmaic_bridge import EVENT_TYPES
from app.openmaic_courses import Actor
from app.openmaic_cue import cue_for
from app.openmaic_classroom import ClassroomController, map_formal_submit
from app.openmaic_remediation import Remediation, require_learned_scene
from app.openmaic_rollout import Blocker, Rollout
from app.openmaic_voice import make_voice_config, public_capabilities


def configured():
    path = os.getenv("MAIC_ROLLOUT_DB")
    if not path:
        return None
    try:
        return Gateway(Rollout(path, Slot.configured()), json.loads(os.getenv("MAIC_RUNTIME_COURSES", "{}")))
    except (ValueError, sqlite3.Error):
        return None


def _route(room, body, snap):
    kind, payload = body.get("type"), body.get("payload")
    mid, seq = body.get("message_id"), body.get("classroom_seq")
    if (body.get("binding") != room.binding or body.get("expected_version") != snap["version"]
            or not isinstance(kind, str) or kind not in EVENT_TYPES or not isinstance(payload, dict)
            or not isinstance(mid, str) or not mid.strip() or len(mid) > 120 or type(seq) is not int
            or snap.get("in_progress_turn_id")):
        raise errors.invalid_input("课堂绑定或事件无效。")
    plan = room._current_plan()
    if "scene_id" in payload:
        plan = room.plan_by_scene.get(str(payload["scene_id"]))
        if not plan:
            return room._reject_result("bridge_version_mismatch")
    if kind == "playback.action_executed":
        index = payload.get("action_index")
        actions = plan["scene"]["actions"]
        if (type(index) is not int or not 0 <= index < len(actions)
                or actions[index]["type"] != payload.get("action_type")):
            return room._reject_result("bridge_version_mismatch")
    action = None
    if kind == "replay.requested":
        try:
            require_learned_scene(snap, plan)
        except ValueError:
            return room._reject_result("scene_not_learned")
    if kind == "question.help_requested" and room.state["gate"]["locked"]:
        try:
            hint = next_hint_request(snap, action_id=mid, expected_version=snap["version"])
        except AssessmentError as exc:
            return room._reject_result(exc.code)
        if hint["level"] >= 4:
            return room._reject_result("hint_limit_reached")
        action = hint["action"]
    if kind == "formal.answer_submitted":
        if payload.get("gate_id") != room.state["gate"]["gate_id"]:
            return room._reject_result("bridge_gate_required")
        try:
            action = map_formal_submit(payload, snap, room.binding, action_id=mid)["action"]
        except ValueError as exc:
            return room._reject_result(str(exc))
    event = room.make_event(kind, payload, classroom_seq=seq, message_id=mid, plan=plan,
                            binding_overrides={"action_index": payload.get("action_index", 0)},
                            now_ms=snap["server_time_ms"])
    outcome = room.handle_event(event)
    if outcome["decision"] == "accept" and action:
        outcome["student_action"] = action
    return outcome


class Gateway:
    def __init__(self, rollout, runtime_courses, *, runtime_scenes=None):
        self.runtime_scenes = runtime_scenes or {}
        self.rollout = rollout
        self.assignments = None
        if not isinstance(runtime_courses, dict) or not all(
            isinstance(mapping, dict) for mapping in runtime_courses.values()
        ):
            raise ValueError("invalid runtime mapping")
        self.runtime_courses = runtime_courses
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="maic-remediation")

    @staticmethod
    def source_segments(kp):
        return [segment["segment_id"] for segment in kp["segments"]]

    def runtime_id(self, book, rev):
        runtime_id = self.runtime_courses.get(book, {}).get(str(rev))
        if (isinstance(runtime_id, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", runtime_id)
                and sum(value == runtime_id for mapping in self.runtime_courses.values()
                        for value in mapping.values()) == 1):
            return runtime_id
        return None

    def _remediation(self, room, service, textbook):
        return Remediation(Path(str(self.rollout.path) + ".remediation"), room, service,
                           self.executor, textbook=textbook)

    def begin_remediation(self, service, student_id, lesson_id, before, *, action_id, confirmed_cause):
        """Trusted diagnosis only. Never accept a cause or prior snapshot from the browser."""
        view = self.request(service, student_id, lesson_id)
        if not view["available"]:
            raise ValueError("inactive classroom")
        room = ClassroomController(view["binding"], view["plans"])
        adapter = self._remediation(room, service, before["lesson"]["plan"]["source_sha256"])
        return adapter.begin(before, action_id=action_id, confirmed_cause=confirmed_cause)

    def request(self, service, student_id, lesson_id, body=None):
        start = time.monotonic()
        try:
            valid = isinstance(body, dict) and len(_json(body)) <= 65536
        except (ValueError, RecursionError):
            valid = False
        if body is not None and not valid:
            raise errors.invalid_input("无效课堂事件。")
        with service._store() as store:
            store.conn.execute("BEGIN")
            session = service._session_for_student(store, student_id, lesson_id)
            if self.assignments:
                user = store.bff.get_student(student_id)
                if not user or user["role"] != 0 or user["tenant_id"] != session["tenant_id"]:
                    return {"available": False}
            snap = service._build_snapshot_for_session(store, session)
            info = snap["lesson"].get("plan") or {}
            if info.get("mode") != "versioned":
                return {"available": False}
            fixed = json.loads(store.repos.plans.for_session(session["id"])["plan_json"])
            anchors = {r[0]: kp_ext(r[1]) for r in store.conn.execute(
                "SELECT anchor,id FROM knowledge_point WHERE chapter_id=?", (session["chapter_id"],))}
        tenant, student, chapter = str(session["tenant_id"]), str(student_id), snap["chapter"]["id"]
        try:
            with self.rollout._transaction() as db:
                row = self.rollout.select(db, tenant, chapter, student)
                if not row:
                    return {"available": False}
                book, rev = row["book"], row["revision"]
                runtime_id = self.runtime_id(book, rev)
                if not runtime_id:
                    raise Blocker(book, rev, "runtime_missing")
                targets = {t["target"]: [s["segment_id"] for s in t["segments"]] for t in fixed["targets"]}
                for kp in row["chapters"][chapter]:
                    target = kp["target"]
                    if (kp["source"]["sha256"] != info["source_sha256"] or target not in anchors
                            or self.source_segments(kp) != targets.get(target)):
                        raise Blocker(book, rev, "source_mismatch")
                plans = [dict(p, kp_id=anchors[p["target"]]) for p in row["plans"]]
                binding = dict(tenant_id=tenant, student_id=student, lesson_id=lesson_id,
                               plan_version_id=info["version_id"], course_id=book, course_version=rev)
                if self.assignments:
                    revision = self.assignments.open_room(
                        Actor(tenant, "student", student), chapter, row, snap, anchors, opening=body is None
                    )
                    if not revision:
                        return {"available": False}
                    binding["assignment_revision"] = revision
                scope = _digest(binding)
                saved = db.execute("SELECT state FROM room_state WHERE scope=?", (scope,)).fetchone()
                room = ClassroomController(binding, plans, snapshot=snap,
                                           state=json.loads(saved[0]) if saved else None)
                scene_map = self.runtime_scenes.get(runtime_id, {})
                payload = (body or {}).get("payload")
                if isinstance(payload, dict) and "runtime_scene_id" in payload:
                    if not payload["runtime_scene_id"] or scene_map.get(str(payload.get("scene_id"))) != payload["runtime_scene_id"]:
                        raise errors.invalid_input("原生场景不属于当前课次。")
                outcome = _route(room, body, snap) if body is not None else None
                if outcome and outcome["decision"] == "accept":
                    state = room.export_state()
                    # Answer content stays exclusively in the teaching service.
                    state["pending_formal"] = state["pending_gate_submits"] = []
                    db.execute("INSERT OR REPLACE INTO room_state VALUES(?,?)", (scope, _json(state)))
                restore = room.build_restore_breakpoint_command(snap)
                if room.state["breakpoints"] and not restore:
                    raise Blocker(book, rev, "restore_failed")
                kind = body["type"] if body else "open"
                code = (outcome or {}).get("code", "ok")
                if kind == "classroom.error":
                    code = "runtime_error"
                db.execute("INSERT INTO bridge_log VALUES(?,?,?,?,?)",
                           (rev, self.rollout.clock(), kind, code, int((time.monotonic() - start) * 1000)))
                prompt = snap.get("prompt") or {}
                kp_id = prompt.get("kp_id") or snap["progress"].get("current_kp_id")
                current_scene = next((p["scene"]["id"] for p in plans
                                      if p["kp_id"] == kp_id and
                                      (not prompt.get("segment_id") or p["segment_id"] == prompt["segment_id"])), None)
                if restore:
                    current_scene = restore["payload"]["scene_id"]
                remediation = None
                if (snap.get("prompt") or {}).get("kind") == "feedback":
                    remediation = self._remediation(room, service, info["source_sha256"]).resume()
                    if remediation["version"] != snap["version"]:
                        raise errors.invalid_input("课堂已更新，请重新读取。")
                    remediation.pop("review", None)
                cues = {p["scene"]["id"]: dict(cue, **room.state.get("cues", {}).get(cue["interactionId"], {}))
                        for p in plans if (cue := cue_for(binding, p))}
                return dict(available=True, cues=cues, waitState=room.state["waitState"],
                            branch=room.state["branch"], widget_state=room.state["widget_state"], expected_version=snap["version"], binding=binding, plans=public_plans(plans), gate=room.state["gate"],
                            remediation=remediation, current_scene_id=current_scene,
                            runtime_scenes=scene_map, runtime_course_id=runtime_id, last_classroom_seq=room.state["last_classroom_seq"],
                            conversation=room.state["conversation"], restore=restore, outcome=outcome,
                            browse_position=room.state["browse_position"], feedback=feedback_presentation(snap),
                            voice=public_capabilities(make_voice_config()))
        except Blocker as exc:
            self.rollout.stop(exc.book, exc.reason, expected_revision=exc.revision)
            return {"available": False}
