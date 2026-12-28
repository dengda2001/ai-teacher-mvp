"""MAIC-06 正式判题与提示适配（纯函数，不写教学权威）。

OpenMAIC 只负责输入、提示和反馈呈现；LangGraph/BFF 的 `/turn`、`/state` 是
verdict/mastery/route/evidence 的唯一来源。本模块提供：
- 题目类别隔离（正式 practice/review、例题 example、临时题 temporary）；
- 固定四级提示（重述/回忆/思路辅助线/完整解法）与提示上限拦截；
- 提交/反馈审计记录（attemptId 仅业务关联，幂等仍靠 action_id+expected_version）；
- pending_review 保留答案与必答门槛、不扣错不放行；后续 remediation 审计；
- 呈现类动作（cue_user/skip/结束 QA/页面完成）不得解除必答 gate。
"""
from __future__ import annotations

from typing import Any

HINT_LEVELS: dict[int, str] = {
    1: "重述",
    2: "回忆",
    3: "思路辅助线",
    4: "完整解法",
}
QUESTION_SOURCES = ("formal_practice", "formal_review", "example", "temporary")
PENDING_VERDICTS = ("needs_judge", "error", "not_graded")
GRADABLE_VERDICTS = ("correct", "incorrect", "partial")
NON_UNLOCKING_PRESENTATION_EVENTS = {
    "cue_user",
    "skip",
    "discussion_confirm",
    "end_qa",
    "page_complete",
    "bypass_question",
    "feedback_followup",
}


class AssessmentError(Exception):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def prompt_hint_level(prompt: dict[str, Any] | None) -> int:
    if not isinstance(prompt, dict):
        return 0
    hint = prompt.get("hint")
    level = hint.get("level") if isinstance(hint, dict) else 0
    try:
        value = int(level or 0)
    except (TypeError, ValueError):
        value = 0
    return max(0, min(value, 4))


def classify_question_source(
    snapshot: dict[str, Any], source_kind: str | None = None
) -> str:
    """分类题目来源；临时题/例题/复习题与正式 practice 隔离。"""
    if source_kind is not None:
        if source_kind not in QUESTION_SOURCES:
            raise AssessmentError("invalid_source_kind", f"unknown source kind: {source_kind}")
        return source_kind
    prompt = snapshot.get("prompt") if isinstance(snapshot, dict) else None
    if not isinstance(prompt, dict) or prompt.get("kind") != "question":
        raise AssessmentError("question_not_active", "current prompt is not a question")
    stage = prompt.get("stage")
    if stage == "practice":
        return "formal_practice"
    if stage == "review":
        return "formal_review"
    if stage == "example":
        return "example"
    return "temporary"


def mastery_policy(source_kind: str) -> dict[str, Any]:
    """题目类别对 mastery/evidence 的准入策略（只定义策略，不写证据）。"""
    if source_kind not in QUESTION_SOURCES:
        raise AssessmentError("invalid_source_kind", f"unknown source kind: {source_kind}")
    formal = source_kind in ("formal_practice", "formal_review")
    return {
        "source_kind": source_kind,
        "mastery_eligible": source_kind == "formal_practice",
        "counts_mastery": source_kind == "formal_practice",
        "evidence_allowed": source_kind == "formal_practice",
        "review_only": source_kind == "formal_review",
        "temporary": source_kind == "temporary",
        "example": source_kind == "example",
        "note": {
            "formal_practice": "正式练习：仅后端 /turn grade 写入 verdict/mastery/route。",
            "formal_review": "复习题：后端 review_grade 判定，不计 mastery。",
            "example": "例题：worked-example 自检展示，不计 mastery。",
            "temporary": "临时题/自由题例：不计 mastery，不写正式证据。",
        }[source_kind],
    }


def next_hint_request(
    snapshot: dict[str, Any],
    *,
    action_id: str,
    expected_version: int,
) -> dict[str, Any]:
    """构造下一级提示动作；固定四级，达到第 4 级后拒绝继续提示。"""
    prompt = snapshot.get("prompt") if isinstance(snapshot, dict) else None
    if (
        not isinstance(prompt, dict)
        or prompt.get("kind") != "question"
        or prompt.get("stage") != "practice"
    ):
        raise AssessmentError("action_not_allowed", "hint is only allowed on a practice question")
    actions = {
        str(action.get("id"))
        for action in (prompt.get("actions") or [])
        if isinstance(action, dict)
    }
    if "hint" not in actions:
        raise AssessmentError("action_not_allowed", "current prompt actions exclude hint")
    current = prompt_hint_level(prompt)
    if current >= max(HINT_LEVELS):
        raise AssessmentError(
            "hint_limit_reached", "four fixed hint levels are exhausted; answer or retry"
        )
    level = current + 1
    return {
        "action": {
            "type": "hint",
            "action_id": action_id,
            "expected_version": int(expected_version),
        },
        "before_level": current,
        "level": level,
        "label": HINT_LEVELS[level],
        "help_level": f"hint_{level}",
    }


def presentation_event_effect(event_type: str) -> dict[str, Any]:
    """呈现类事件不能解除必答 gate、不能写判题证据或推进教学。"""
    if event_type not in NON_UNLOCKING_PRESENTATION_EVENTS:
        raise AssessmentError("unknown_presentation_event", event_type)
    return {
        "event_type": event_type,
        "unlocks_gate": False,
        "teaching_changed": False,
        "creates_evidence": False,
        "reason": "presentation_only",
    }


def _base_audit(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    action_id: str,
    expected_version: int,
    attempt_id: str | None,
    source_kind: str,
) -> dict[str, Any]:
    prompt = before.get("prompt") if isinstance(before, dict) else None
    if not isinstance(prompt, dict) or prompt.get("kind") != "question":
        raise AssessmentError("question_not_active", "before snapshot must be a question")
    if after.get("lesson_id") != before.get("lesson_id"):
        raise AssessmentError("lesson_mismatch", "before/after lesson mismatch")
    if int(after.get("version", 0)) <= int(before.get("version", 0)):
        raise AssessmentError("version_not_advanced", "submit did not advance snapshot version")
    return {
        "action_id": action_id,
        "expected_version": int(expected_version),
        "attemptId": attempt_id,
        "questionVersionId": prompt.get("question_id"),
        "kpId": prompt.get("kp_id"),
        "lesson_session_id": before.get("lesson_id"),
        "practice_kind": prompt.get("stage"),
        "source_kind": source_kind,
        "hint_level": prompt_hint_level(prompt),
        "hint_label": HINT_LEVELS.get(prompt_hint_level(prompt)),
        "version_before": int(before.get("version", 0)),
        "version_after": int(after.get("version", 0)),
    }


def evidence_policy(record: dict[str, Any]) -> dict[str, Any]:
    """依据审计记录计算独立证据/换题验证策略（不修改后端 mastery）。"""
    source = record.get("source_kind")
    help_level = record.get("help_level")
    attempt_current = int(record.get("attempt_current") or 1)
    hint_level = int(record.get("hint_level") or 0)
    previously_answered = bool(record.get("previously_answered"))
    asked = bool(record.get("asked"))
    verdict = record.get("verdict")
    eligible = (
        source == "formal_practice"
        and record.get("practice_kind") == "practice"
        and verdict in GRADABLE_VERDICTS
    )
    help_used = (
        hint_level > 0
        or asked
        or help_level in ("hint", "question", "repeat")
        or attempt_current > 1
        or previously_answered
    )
    independent = (
        eligible
        and hint_level == 0
        and help_level == "independent"
        and attempt_current == 1
        and not asked
        and not previously_answered
    )
    return {
        "mastery_eligible": eligible,
        "independent_evidence": independent,
        "requires_new_question_verification": help_used,
        "help_used": help_used,
        "help_level": help_level,
        "attempt_current": attempt_current,
    }


def build_submission_audit(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    action_id: str,
    expected_version: int,
    source_kind: str | None = None,
    attempt_id: str | None = None,
    attempt_current: int = 1,
    previously_answered: bool = False,
    asked: bool = False,
) -> dict[str, Any]:
    """根据提交前后真实快照生成审计记录；不计算 verdict/mastery。"""
    source = classify_question_source(before, source_kind)
    base = _base_audit(
        before,
        after,
        action_id=action_id,
        expected_version=expected_version,
        attempt_id=attempt_id,
        source_kind=source,
    )
    base.update(
        {
            "attempt_current": int(attempt_current),
            "asked": bool(asked),
            "previously_answered": bool(previously_answered),
        }
    )
    if source == "example" or (before.get("prompt") or {}).get("stage") == "example":
        timeline = after.get("timeline") or []
        before_timeline_len = len(before.get("timeline") or [])
        if len(timeline) <= before_timeline_len:
            raise AssessmentError("example_entry_missing", "example submit added no timeline entry")
        entry = timeline[-1]
        if entry.get("kind") != "example":
            raise AssessmentError("example_entry_missing", "last entry is not example")
        self_check = entry.get("self_check") or {}
        base.update(
            {
                "source_kind": "example",
                "practice_kind": "example",
                "verdict": self_check.get("verdict"),
                "verdict_detail": self_check.get("detail"),
                "mastery": None,
                "help_level": "not_mastery",
                "mastery_eligible": False,
                "independent_evidence": False,
                "requires_new_question_verification": False,
                "help_used": False,
                "pending_review": False,
                "route": "example_to_practice",
                "timeline_entry_kind": entry.get("kind"),
                "timeline_entry_id": entry.get("id"),
                "timeline_verdict": self_check.get("verdict"),
            }
        )
        return base
    prompt_after = after.get("prompt") if isinstance(after.get("prompt"), dict) else None
    if not isinstance(prompt_after, dict) or prompt_after.get("kind") != "feedback":
        raise AssessmentError("feedback_missing", "formal submit did not end in feedback prompt")
    if prompt_after.get("question_id") != base["questionVersionId"]:
        raise AssessmentError("question_mismatch", "feedback question does not match submission")
    if prompt_after.get("stage") != base["practice_kind"]:
        raise AssessmentError("stage_mismatch", "feedback stage does not match submission")
    verdict = prompt_after.get("verdict")
    pending = verdict not in GRADABLE_VERDICTS
    if source == "formal_practice":
        masteries = prompt_after.get("mastery")
        if isinstance(masteries, dict):
            base["mastery"] = dict(masteries)
        else:
            base["mastery"] = None
    else:
        base["mastery"] = None
    support = prompt_after.get("support")
    if not isinstance(support, str) or not support:
        if source == "formal_practice":
            from domain.practice_evidence import practice_support

            support = practice_support(
                int(attempt_current),
                0,
                int(base["hint_level"]),
                asked=asked,
                previously_answered=previously_answered,
            )
        else:
            support = "not_mastery"
    base.update(
        {
            "verdict": verdict,
            "verdict_detail": prompt_after.get("detail"),
            "help_level": support,
            "pending_review": pending,
            "route": "pending_review" if pending else (
                "practice_route" if source == "formal_practice" else "review_route"
            ),
            "timeline_entry_kind": (after.get("timeline") or [{}])[-1].get("kind"),
        }
    )
    policy = evidence_policy(base)
    base.update(policy)
    return base


def pending_review_record(
    audit: dict[str, Any],
    *,
    preserved_answer: Any = None,
    retry_allowed: bool = True,
    feedback_actions: list[str] | None = None,
    reason: str | None = None,
) -> dict[str, Any] | None:
    """无法自动判定（needs_judge/error）时建立待复核记录：保留答案与必答门槛。"""
    if not audit.get("pending_review"):
        return None
    return {
        "status": "pending_review",
        "attemptId": audit.get("attemptId"),
        "questionVersionId": audit.get("questionVersionId"),
        "kpId": audit.get("kpId"),
        "lesson_session_id": audit.get("lesson_session_id"),
        "practice_kind": audit.get("practice_kind"),
        "source_kind": audit.get("source_kind"),
        "action_id": audit.get("action_id"),
        "expected_version": audit.get("expected_version"),
        "verdict": audit.get("verdict"),
        "reason": reason or audit.get("verdict_detail"),
        "hint_level": audit.get("hint_level"),
        "attempt_current": audit.get("attempt_current"),
        "help_level": audit.get("help_level"),
        "asked": audit.get("asked"),
        "previously_answered": audit.get("previously_answered"),
        "preserved_answer": preserved_answer,
        "gate_locked": True,
        "unlocks_gate": False,
        "mastery_eligible": False,
        "counts_as_wrong": False,
        "retry_allowed": bool(retry_allowed),
        "feedback_actions": list(feedback_actions or []),
        "resolved": False,
    }


def resolve_pending_review(
    record: dict[str, Any],
    *,
    verdict: str,
    detail: str | None = None,
    mastery: dict[str, Any] | None = None,
    independent_evidence: bool = False,
) -> dict[str, Any]:
    """复核/重判完成后更新记录；verdict/mastery 必须由后端结果提供，不本地猜测。"""
    if record.get("status") != "pending_review" or record.get("resolved"):
        raise ValueError("pending review is required")
    if verdict not in GRADABLE_VERDICTS:
        raise ValueError("a final backend verdict is required")
    policy = evidence_policy({**record, "verdict": verdict})
    eligible = policy["mastery_eligible"]
    updated = dict(record)
    updated.update(
        {
            "status": "graded",
            "resolved": True,
            "resolved_verdict": verdict,
            "resolved_detail": detail,
            "mastery": mastery if eligible else None,
            "mastery_eligible": eligible,
            "independent_evidence": independent_evidence is True and policy["independent_evidence"],
            "requires_new_question_verification": policy["requires_new_question_verification"],
            "gate_locked": False,
        }
    )
    return updated


def feedback_presentation(snapshot: dict[str, Any]) -> dict[str, Any] | None:
    """提供给 OpenMAIC 呈现的反馈视图；字段全部来自后端快照，不做本地判分。"""
    prompt = snapshot.get("prompt") if isinstance(snapshot, dict) else None
    if not isinstance(prompt, dict) or prompt.get("kind") != "feedback":
        return None
    return {
        "prompt_id": prompt.get("prompt_id"),
        "stage": prompt.get("stage"),
        "question_id": prompt.get("question_id"),
        "verdict": prompt.get("verdict"),
        "detail": prompt.get("detail"),
        "feedback": prompt.get("feedback"),
        "mastery": prompt.get("mastery") if prompt.get("stage") == "practice" else None,
        "actions": [
            {"id": action.get("id"), "label": action.get("label"), "variant": action.get("variant")}
            for action in (prompt.get("actions") or [])
            if isinstance(action, dict)
        ],
    }
