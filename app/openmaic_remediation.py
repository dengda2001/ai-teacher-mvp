"""Server-side remediation overlay. Workers can publish lessons, never student routes."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from concurrent.futures import Executor
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from api.view import SnapshotBuilder, kp_ext
from app.openmaic_assessment import build_submission_audit
from app.openmaic_classroom import ClassroomController

# Closed vocabulary only. Never pass feedback, diagnosis.evidence or submitted text.
BOARD = {
    "unit": "把每个量的原单位和目标单位写成两列，标出换算倍率。",
    "formula": "圈出要求的量，写出含它的关系式，再逐一标明适用条件。",
    "reading": "把题干分成已知条件、限制和所求量，逐行核对。",
    "calculation": "先估算数量级，再逐行复算，找出第一次不一致的地方。",
    "concept": "写出定义中的必要条件，再举一个不满足其中一条的反例。",
}
STRATEGIES = {
    0: "先用自己的话解释这一步为什么成立。",
    1: "对照教材例题，把相同条件和发生变化的条件分别标出来。",
    4: "每次只写一步，在旁边写出依据，核对后再继续。",
}


@dataclass(frozen=True)
class PlanKey:
    textbook: str
    kp: str
    cause: str
    strategy: int
    generation: str


def generate_lesson(key: PlanKey) -> tuple[str, ...]:
    """Offline whiteboard lesson. No new assessment questions or grading."""
    return (STRATEGIES[key.strategy], BOARD[key.cause],
            "遮住原来的步骤，重新说明关键依据。回到课堂后按老师的安排继续。")


def _encode(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def read_context(service, binding: dict, *, action_id: str | None = None) -> dict:
    """Read the owner's BFF snapshot and the corresponding LangGraph checkpoint."""
    student = int(binding["student_id"])
    with service._store() as store:
        store.conn.execute("BEGIN")
        row = service._session_for_student(store, student, binding["lesson_id"])
        if str(row["tenant_id"]) != str(binding["tenant_id"]):
            raise ValueError("bridge_identity_mismatch")
        snap = service._build_snapshot_for_session(store, row)
        version = (snap["lesson"].get("plan") or {}).get("version_id")
        if version is not None and version != binding["plan_version_id"]:
            raise ValueError("bridge_version_mismatch")
        thread = f"{student}:{row['chapter_id']}:{row['id']}"
        checkpoint = service.checkpointer.get({"configurable": {"thread_id": thread}})
        graph = (checkpoint or {}).get("channel_values", {})
        prompt = snap.get("prompt") or {}
        builder = SnapshotBuilder(store, row, snap["server_time_ms"])
        item = builder.item_row(prompt.get("question_id")) or {}
        target = item.get("knowledge_point_id") or graph.get("kp_id")
        progress = store.repos.progress.get(student, target) if target else None
        strategy = (progress or {}).get("strategy", 0)
        if target == graph.get("kp_id"):
            strategy = graph.get("strategy", strategy)
        if action_id is not None:
            idem = store.bff.get_idempotency(row["id"], action_id)
            if not idem or idem["status"] != 1:
                raise ValueError("missing_submission")
            action = json.loads(idem["action_payload"])
            if action["type"] != "submit":
                raise ValueError("missing_submission")
        else:
            idem = action = {}
        return {
            "snapshot": snap, "kp": kp_ext(target), "strategy": strategy,
            "passed": (progress or {}).get("status") == 2,
            "submitted_version": idem.get("final_version"),
            "expected_version": action.get("expected_version"),
            "review": {k: graph[k] for k in (
                "review_items", "review_index", "review_deadline_ms", "review_done",
                "review_timeout",
            ) if k in graph},
        }


def require_learned_scene(snap, plan):
    learned = {k["id"] for k in snap["progress"]["kps"] if k["status"] == "passed"}
    if not plan or plan["kp_id"] not in learned:
        raise ValueError("scene_not_learned")


class Remediation:
    """One server-managed classroom binding. Reopen the same database on reconnect."""

    def __init__(self, path: Path, classroom: ClassroomController, service, executor: Executor,
                 *, textbook: str, generation: str = "1",
                 generate: Callable[[PlanKey], tuple[str, ...]] = generate_lesson,
                 timeout_s: float = 30):
        if not textbook or not generation or timeout_s <= 0:
            raise ValueError("invalid remediation configuration")
        self.path, self.room, self.service = path, classroom, service
        self.executor, self.generate = executor, generate
        self.textbook, self.generation, self.timeout = textbook, generation, timeout_s
        self.binding = dict(classroom.binding)
        self.scope = _encode([self.binding[k] for k in (
            "tenant_id", "student_id", "lesson_id", "plan_version_id",
            "course_id", "course_version",
        )] + [textbook, generation])
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS remediation_plan(
                    key TEXT PRIMARY KEY, version TEXT NOT NULL, steps TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS remediation_attempt(
                    scope TEXT, version INTEGER, attempt TEXT NOT NULL, key TEXT NOT NULL,
                    prompt TEXT NOT NULL, status TEXT NOT NULL, token TEXT, expires REAL,
                    PRIMARY KEY(scope,version), UNIQUE(scope, attempt));
                CREATE TABLE IF NOT EXISTS remediation_browse(
                    scope TEXT PRIMARY KEY, version INTEGER, scene TEXT, position INTEGER);
            """)

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _live(self, action_id=None):
        if self.binding != self.room.binding:
            raise ValueError("bridge_identity_mismatch")
        ctx = read_context(self.service, self.binding, action_id=action_id)
        snap = ctx["snapshot"]
        self.room.apply_snapshot(snap)
        until = snap["lesson"]["ends_at_ms"]
        if (snap.get("prompt") or {}).get("stage") == "review":
            until = min(until, ctx["review"].get("review_deadline_ms") or until)
            for deadline in snap["deadlines"]:
                if deadline["kind"] == "review":
                    until = min(until, deadline["at_ms"])
        ctx["remaining_ms"] = max(0, until - snap["server_time_ms"])
        return ctx

    @staticmethod
    def _eligible(ctx):
        snap = ctx["snapshot"]
        p = snap.get("prompt") or {}
        return (snap["status"] == "active" and not snap.get("in_progress_turn_id")
                and ctx["remaining_ms"] > 0 and not ctx["passed"]
                and p.get("kind") == "feedback" and p.get("stage") in ("practice", "review")
                and p.get("verdict") in ("incorrect", "partial")
                and ctx["kp"] and ctx["strategy"] in STRATEGIES
                and not any(k["id"] == ctx["kp"] and k["status"] == "passed"
                            for k in snap["progress"]["kps"]))

    def begin(self, before: dict, *, action_id: str, confirmed_cause: str) -> dict:
        """Called by the trusted teaching adapter with a confirmed category only."""
        ctx = self._live(action_id)
        snap = ctx["snapshot"]
        if not self._eligible(ctx) or confirmed_cause not in BOARD:
            return self._view(ctx)
        if ctx["expected_version"] != before["version"] or ctx["submitted_version"] != snap["version"]:
            raise ValueError("stale_submission")
        audit = build_submission_audit(before, snap, action_id=action_id,
                                       expected_version=before["version"])
        if audit["kpId"] != ctx["kp"] or audit["source_kind"] not in ("formal_practice", "formal_review"):
            raise ValueError("wrong_target")
        plan = snap["lesson"].get("plan") or {}
        if plan.get("source_sha256") and plan["source_sha256"] != self.textbook:
            raise ValueError("bridge_version_mismatch")
        key = PlanKey(self.textbook, ctx["kp"], confirmed_cause, ctx["strategy"], self.generation)
        encoded = _encode(asdict(key))
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO remediation_attempt VALUES(?,?,?,?,?,'queued',NULL,NULL)",
                       (self.scope, snap["version"], action_id, encoded, snap["prompt"]["prompt_id"]))
            row = self._attempt(db, snap)
            if not row or row["attempt"] != action_id or row["key"] != encoded:
                raise ValueError("attempt_conflict")
        return self._view(ctx, row)

    def _attempt(self, db, snap):
        return db.execute("SELECT * FROM remediation_attempt WHERE scope=? AND version=?",
                          (self.scope, snap["version"])).fetchone()

    def resume(self, *, retry=False) -> dict:
        ctx = self._live()
        snap = ctx["snapshot"]
        with self._db() as db:
            row = self._attempt(db, snap)
            browse = db.execute("SELECT * FROM remediation_browse WHERE scope=? AND version=?",
                                (self.scope, snap["version"])).fetchone()
        if browse and self.room.state.get("browse_position") is None:
            try:
                restored = self._replay(snap, browse["scene"], browse["position"])
            except (ValueError, KeyError, TypeError):
                restored = {}
            if restored.get("effect") != "classroom_position":
                with self._db() as db:
                    db.execute("DELETE FROM remediation_browse WHERE scope=? AND version=? "
                               "AND scene IS ? AND position IS ?",
                               (self.scope, snap["version"], browse["scene"], browse["position"]))
        return self._view(ctx, row, retry=retry)

    def _view(self, ctx, row=None, *, retry=False):
        snap = ctx["snapshot"]
        out = {"route": "mainline", "review": ctx["review"], "remaining_ms": ctx["remaining_ms"],
               "version": snap["version"], "gate": self.room.state["gate"].copy()}
        if not row or not self._eligible(ctx):
            return out
        key = PlanKey(**json.loads(row["key"]))
        if (key.kp != ctx["kp"] or key.strategy != ctx["strategy"]
                or row["prompt"] != snap["prompt"]["prompt_id"]):
            return out
        token = None
        with self._db() as db:
            row = self._attempt(db, snap)
            status = row["status"]
            if status == "closed":
                return out
            out["attempt_id"] = row["attempt"]
            now = time.time()
            if status == "running" and row["expires"] <= now:
                status = "failed"
                db.execute("UPDATE remediation_attempt SET status='failed' WHERE token=?", (row["token"],))
            plan = db.execute("SELECT * FROM remediation_plan WHERE key=?", (row["key"],)).fetchone()
            if plan and (status != "failed" or retry):
                return {**out, "route": "lesson", "plan_version": plan["version"],
                        "steps": json.loads(plan["steps"])}
            if status == "queued" or (status == "failed" and retry):
                token = uuid.uuid4().hex
                status = "running"
                db.execute("UPDATE remediation_attempt SET status=?,token=?,expires=? "
                           "WHERE scope=? AND version=?",
                           (status, token, now+self.timeout, self.scope, snap["version"]))
        if token:
            try:
                self.executor.submit(self._work, key, token)
            except RuntimeError:
                self._failed(token)
                status = "failed"
        return {**out, "route": "whiteboard", "instruction": BOARD[key.cause], "job": status}

    def _failed(self, token):
        with self._db() as db:
            db.execute("UPDATE remediation_attempt SET status='failed' WHERE token=? AND status='running'",
                       (token,))

    def _work(self, key, token):
        try:
            steps = self.generate(key)
            if not isinstance(steps, tuple) or not steps or not all(
                    isinstance(s, str) and s.strip() for s in steps):
                raise ValueError("invalid lesson")
            encoded = _encode(asdict(key))
            body = _encode(steps)
            version = hashlib.sha256((encoded + body).encode()).hexdigest()
            with self._db() as db:
                db.execute("INSERT OR IGNORE INTO remediation_plan VALUES(?,?,?)",
                           (encoded, version, body))
                db.execute("UPDATE remediation_attempt SET status=CASE WHEN expires>? "
                           "THEN 'ready' ELSE 'failed' END WHERE token=? AND status='running'",
                           (time.time(), token))
        except Exception:
            self._failed(token)

    def return_mainline(self, attempt_id: str | None = None):
        """Without an attempt ID only leave replay, preserving any live remediation."""
        ctx = self._live()
        snap = ctx["snapshot"]
        with self._db() as db:
            row = self._attempt(db, snap)
            if attempt_id is not None:
                if (not row or row["attempt"] != attempt_id
                        or row["prompt"] != (snap.get("prompt") or {}).get("prompt_id")):
                    raise ValueError("stale_attempt")
                if row["status"] == "closed":
                    return self._view(ctx)
                db.execute("UPDATE remediation_attempt SET status='closed' WHERE scope=? AND version=?",
                           (self.scope, snap["version"]))
                row = None
            db.execute("DELETE FROM remediation_browse WHERE scope=? AND version=?",
                       (self.scope, snap["version"]))
        with self.room._lock:
            position = self.room.state.get("browse_position") or {}
            if position.get("reason") == "replay" and self.room.state["snapshot_version"] == snap["version"]:
                self.room.state["browse_position"] = None
        return self._view(ctx, row)

    def _replay(self, snap, scene, position):
        plan = self.room.plan_by_scene.get(scene)
        require_learned_scene(snap, plan)
        event = self.room.make_event("replay.requested", {
            "target_kp_id": plan["kp_id"], "scene_id": scene, "action_index": position,
            "from_stage": (snap.get("prompt") or {}).get("stage"),
        }, plan=plan, binding_overrides={"action_index": position})
        return self.room.handle_event(event)

    def replay(self, scene: str, position: int = 0):
        snap = self._live()["snapshot"]
        result = self._replay(snap, scene, position)
        if result.get("effect") == "classroom_position":
            with self._db() as db:
                db.execute("INSERT OR REPLACE INTO remediation_browse VALUES(?,?,?,?)",
                           (self.scope, snap["version"], scene, position))
        return result
