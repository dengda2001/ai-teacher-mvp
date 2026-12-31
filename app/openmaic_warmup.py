"""MAIC-15D-0: heat practice warm-up single concept check (local-only).

A native OpenMAIC `single` question placed immediately before the heat practice
scene. Selecting an option gives immediate local feedback: a correct option
explains the principle, a wrong option explains the corresponding misconception,
and the learner can retry locally. Nothing here emits formal events, grades,
mastery, unlocking or progress.
"""
from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from app import openmaic_scenes as native

SCHEMA = "openmaic-warmup/1"

WARMUP: dict[str, Any] = {
    "schema": SCHEMA,
    "version": "heat-warmup-v1",
    "kp_id": "heat",
    "before_role": "practice",
    "title": "Quick check: heating power",
    "question": {
        "id": "heat-warmup-single-v1",
        "type": "single",
        "question": "With resistance and time fixed, what happens to the heating power when the current doubles?",
        "options": [
            {"value": "A", "label": "It stays the same"},
            {"value": "B", "label": "It doubles"},
            {"value": "C", "label": "It becomes four times as large"},
            {"value": "D", "label": "It becomes eight times as large"},
        ],
        "points": 1,
    },
    "feedback": {
        "A": {"correct": False, "title": "Stays the same",
              "text": "Heating power depends on the current, so it cannot stay the same when the current changes. Look again at P = I²R: the current is a factor."},
        "B": {"correct": False, "title": "Doubles",
              "text": "This treats power as directly proportional to current. In P = I²R the current is squared: doubling it gives 2 × 2 = 4 times the power, not 2 times."},
        "C": {"correct": True, "title": "Four times as large",
              "text": "Correct. With resistance fixed, P = I²R: doubling the current multiplies the squared factor by 2² = 4, so the heating power becomes four times as large."},
        "D": {"correct": False, "title": "Eight times as large",
              "text": "This would need a cube law. In P = I²R only the current is squared, so doubling the current multiplies the power by 4, not 8."},
    },
    "anchors": [
        {"scene": "reading", "selector": "#cue165",
         "quote": "For a resistor, P = VI = I²R = V²/R. At constant power, the electrical work done is W = Pt = I²Rt."}
    ],
}


def validate_spec(spec: Any) -> None:
    if not isinstance(spec, dict) or spec.get("schema") != SCHEMA:
        raise ValueError("invalid_warmup_schema")
    allowed = {"schema", "version", "kp_id", "before_role", "title", "question", "feedback", "anchors"}
    if set(spec) - allowed:
        raise ValueError("invalid_warmup_fields")
    for key in ("version", "kp_id", "before_role", "title"):
        if not isinstance(spec.get(key), str) or not spec[key].strip():
            raise ValueError("invalid_warmup_fields")
    question = spec.get("question")
    if not isinstance(question, dict) or set(question) != {"id", "type", "question", "options", "points"}:
        raise ValueError("invalid_warmup_question")
    if question["type"] != "single" or not isinstance(question.get("id"), str) or not question["id"].strip():
        raise ValueError("invalid_warmup_question")
    if not isinstance(question.get("question"), str) or not question["question"].strip() or "<" in question["question"]:
        raise ValueError("invalid_warmup_question")
    options = question.get("options")
    if not isinstance(options, list) or not 2 <= len(options) <= 4:
        raise ValueError("invalid_warmup_options")
    values: list[str] = []
    for option in options:
        if (not isinstance(option, dict) or set(option) != {"value", "label"}
                or not isinstance(option["value"], str) or not option["value"].strip()
                or not isinstance(option["label"], str) or not option["label"].strip()):
            raise ValueError("invalid_warmup_options")
        values.append(option["value"])
    if len(set(values)) != len(values):
        raise ValueError("invalid_warmup_options")
    feedback = spec.get("feedback")
    if not isinstance(feedback, dict) or set(feedback) != set(values):
        raise ValueError("invalid_warmup_feedback")
    correct = 0
    for item in feedback.values():
        if (not isinstance(item, dict) or set(item) != {"correct", "title", "text"}
                or type(item["correct"]) is not bool
                or not isinstance(item["title"], str) or not item["title"].strip()
                or not isinstance(item["text"], str) or not item["text"].strip()):
            raise ValueError("invalid_warmup_feedback")
        correct += int(item["correct"])
    if correct != 1:
        raise ValueError("invalid_warmup_feedback")
    anchors = spec.get("anchors")
    if not isinstance(anchors, list) or not anchors:
        raise ValueError("invalid_warmup_anchors")
    for anchor in anchors:
        if (not isinstance(anchor, dict)
                or not all(isinstance(anchor.get(key), str) and anchor[key].strip()
                           for key in ("scene", "selector", "quote"))):
            raise ValueError("invalid_warmup_anchors")


def native_question(spec: dict[str, Any] = WARMUP) -> dict[str, Any]:
    """Return the native quiz question only; answer/analysis/feedback stay out of scene content."""
    validate_spec(spec)
    question = copy.deepcopy(spec["question"])
    return {
        "id": question["id"],
        "type": question["type"],
        "question": question["question"],
        "options": copy.deepcopy(question["options"]),
        "points": question["points"],
    }


def client_fixture(spec: dict[str, Any] = WARMUP) -> dict[str, Any]:
    """Local feedback fixture embedded in the disposable rehearsal client patch."""
    validate_spec(spec)
    correct = next(value for value, item in spec["feedback"].items() if item["correct"])
    return {
        "id": spec["question"]["id"],
        "version": spec["version"],
        "question": spec["question"]["question"],
        "options": copy.deepcopy(spec["question"]["options"]),
        "correct": correct,
        "feedback": {
            value: {"correct": item["correct"], "title": item["title"], "text": item["text"]}
            for value, item in spec["feedback"].items()
        },
    }


class WarmupSession:
    """Local-only warm-up state: per-option feedback and retries; no formal writes."""

    def __init__(self, spec: dict[str, Any] = WARMUP, *, owner: str, course_version: str):
        validate_spec(spec)
        if not isinstance(owner, str) or not owner.strip():
            raise ValueError("warmup_owner_required")
        if not isinstance(course_version, str) or not course_version.strip():
            raise ValueError("warmup_version_required")
        self.spec = copy.deepcopy(spec)
        self.binding = {
            "owner": owner,
            "courseVersion": course_version,
            "questionVersionId": spec["question"]["id"],
            "version": spec["version"],
        }
        self.selected: str | None = None
        self.retries = 0
        self.local_history: list[dict[str, Any]] = []
        self.formal_events: list[dict[str, Any]] = []

    def _check(self, owner: str, course_version: str) -> None:
        if owner != self.binding["owner"] or course_version != self.binding["courseVersion"]:
            raise PermissionError("warmup_binding")

    def select(self, owner: str, course_version: str, value: str) -> dict[str, Any]:
        self._check(owner, course_version)
        if value not in self.spec["feedback"]:
            raise ValueError("warmup_option_invalid")
        self.selected = value
        item = self.spec["feedback"][value]
        self.local_history.append({"kind": "select", "value": value, "correct": item["correct"]})
        return {"selected": value, "correct": item["correct"], "title": item["title"],
                "feedback": item["text"], "can_retry": True, "formal_events": 0}

    def retry(self, owner: str, course_version: str) -> dict[str, Any]:
        self._check(owner, course_version)
        self.selected = None
        self.retries += 1
        self.local_history.append({"kind": "retry"})
        return self.state()

    def state(self) -> dict[str, Any]:
        item = self.spec["feedback"].get(self.selected) if self.selected else None
        return {
            "binding": copy.deepcopy(self.binding),
            "selected": self.selected,
            "feedback": None if item is None else {"correct": item["correct"], "title": item["title"], "text": item["text"]},
            "retries": self.retries,
            "formal_events": 0,
        }


def _sha(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def insert_warmup(course: dict[str, Any], spec: dict[str, Any] = WARMUP) -> dict[str, Any]:
    """Insert exactly one native single-question quiz scene before the KP practice scene."""
    validate_spec(spec)
    plans = course["plans"]
    target, before_role = spec["kp_id"], spec["before_role"]
    if any(plan.get("kp_id") == target and plan.get("role") == "warmup" for plan in plans):
        raise ValueError("warmup_already_present")
    anchor = next(
        (plan for plan in plans if plan.get("kp_id") == target and plan.get("role") == before_role),
        None,
    )
    if anchor is None:
        raise ValueError("warmup_anchor_missing")
    revision = _sha([course.get("course_version"), spec["version"], spec["question"]["id"]])
    plan = {
        "scene": {
            "id": "scene_warmup_" + revision[:16],
            "stageId": anchor["scene"].get("stageId") or ("stage_" + revision[:16]),
            "title": spec["title"],
            "order": anchor["scene"].get("order", 1),
            "type": "quiz",
            "content": {"type": "quiz", "questions": [native_question(spec)]},
            "actions": [],
        },
        "scene_type": "quiz",
        "title": spec["title"],
        "kp_id": target,
        "role": "warmup",
        "source_revision": anchor.get("source_revision"),
        "revision": revision,
        "segment_id": f"{revision}:warmup",
        "fallback_revision": None,
        "source_order": anchor.get("source_order"),
        "anchors": copy.deepcopy(spec["anchors"]),
        "assets": [],
        "evidence": {
            "action": {
                "type": "warmup_quiz",
                "questionVersionId": spec["question"]["id"],
                "version": spec["version"],
                "anchors": copy.deepcopy(spec["anchors"]),
                "formal_events": False,
            }
        },
        "upstream_snapshot": native.UPSTREAM_SNAPSHOT,
        "status": "validated",
        "playback_policy": {"effect_auto_clear_ms": native.EFFECT_AUTO_CLEAR_MS},
        "warmup": {
            "schema": spec["schema"],
            "version": spec["version"],
            "question_id": spec["question"]["id"],
            "question_version": spec["version"],
            "expects": "single",
            "formal_events": False,
        },
    }
    plans.insert(plans.index(anchor), plan)
    for order, item in enumerate(plans, 1):
        item["scene"]["order"] = order
    course["course_version"] = revision
    course["rehearsal_sha256"] = revision
    return plan


if __name__ == "__main__":
    print(json.dumps(client_fixture(), ensure_ascii=False))
