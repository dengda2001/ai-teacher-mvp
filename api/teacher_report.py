"""Teacher-only, chapter-wide report. Never use the student development cookie."""
from __future__ import annotations

import hmac
import json
import os
import re
from collections import Counter

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.seed import CHAPTER_CODE
from domain.practice_evidence import practice_support
from infra.sqlite.teacher_report import report_reader
from .view import input_spec_from_item, iv_ext, kp_ext, verdict_str

router = APIRouter(prefix="/api/teacher")
HEADERS = {"Cache-Control": "private, no-store", "Vary": "Authorization"}
ADVICE = {
    "untested": "安排一道独立短题，先了解学生当前的思路。",
    "explained": "请学生用自己的话复述要点，再决定是否需要补充讲解。",
    "pending": "先核对待判原答，判分完成前不作错因判断。",
    "incorrect": "请学生复述解题步骤，核对第一处出错的位置。",
    "partial": "逐问对照原答，先补全缺失的步骤。",
    "independent": "换一个情境，隔天再独立验证一次。",
    "assisted": "撤去提示，换一道同知识点的新题独立完成。",
    "repeat": "换一道未见过的同类题，确认能否独立应用。",
    "review": "用新练习核对复习结果，避免把回忆当作首次独立完成。",
    "unknown": "下次记录提示和提问情况，再判断独立完成能力。",
}
CAUSE_ADVICE = {
    "concept": "请学生解释关键概念及适用条件，核对理解。",
    "formula": "请学生说明选用这个公式的依据，再核对各符号。",
    "calculation": "让学生逐步口述代入与运算，核对第一处差异。",
    "reading": "让学生圈出已知条件和题目所求，再复述题意。",
    "unit": "让学生逐项标注单位，核对换算后再代入。",
}


def _object(raw):
    try:
        data = json.loads(raw or "{}")
    except (ValueError, TypeError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _fields(row):
    """Render the student's literal input with public labels from its original version."""
    values = _object(row["submitted"])
    if not values:
        return []
    try:
        spec = input_spec_from_item(dict(row))
        result = []
        if spec["kind"] == "numeric":
            for field in [*spec["fields"], *spec.get("written", [])]:
                label = field.get("label") or field["key"]
                if field.get("unit"):
                    label += f" ({field['unit']})"
                result.append(dict(label=label, value=str(values.get(field["key"], ""))))
        elif spec["kind"] == "multi_part":
            for part in spec["parts"]:
                answer = values.get(part["id"], {})
                kind = part["input"]["kind"]
                if kind == "choice":
                    options = {o["id"]: o["label"] for o in part["input"]["options"]}
                    text = "、".join(options.get(key, key) for key in answer.get("selected", []))
                elif kind == "numeric":
                    text = "；".join(
                        f"{f.get('label') or f['key']} = {answer['values'][f['key']]}"
                        for f in part["input"]["fields"]
                    ) if answer else ""
                else:
                    text = answer.get("text", "")
                result.append(dict(label=part["label"], value=text))
        return result
    except (ValueError, TypeError, KeyError, AttributeError):
        return []  # Keep the raw submission even for legacy specs.


def _diagnoses(logs, by_submission, legacy):
    explained = set()
    current = None
    for row in logs:
        payload = _object(row["payload"])
        lesson = row["lesson_session_id"]
        if row["kind"] == 0:
            explained.add(payload.get("kp_id"))
        if row["kind"] == 3:
            sid = payload.get("_submission_id")
            if sid:
                current = by_submission.get((lesson, sid))
            else:
                attempt = (payload.get("attempt") or {}).get("current")
                candidates = legacy.get((lesson, payload.get("question_id"), attempt), [])
                current = candidates[0] if len(candidates) == 1 else None
        elif row["kind"] != 1 or payload.get("stage") not in ("practice", "feedback"):
            current = None
        if not current or current["lesson_id"] != str(lesson) or current["verdict"] not in ("incorrect", "partial"):
            continue
        info = payload.get("_diagnosis")
        if not isinstance(info, dict) or info.get("category") not in (*CAUSE_ADVICE, "unknown"):
            continue
        status, quote = info.get("status"), info.get("evidence")
        if status not in ("candidate", "revised", "discussed") or not isinstance(quote, str) or not 0 < len(quote) <= 160:
            continue
        source = "clarification" if status == "revised" else "submission"
        evidence = payload.get("question") if source == "clarification" else current["submitted"]
        if isinstance(evidence, str) and quote in evidence:
            current["diagnosis"] = dict(category=info["category"], status=status, evidence=quote, source=source)
    return explained


def _result(attempt):
    verdict = attempt["verdict"]
    if verdict == "correct":
        return "assisted" if attempt["support"] in ("hint", "question") else attempt["support"]
    return verdict if verdict in ("incorrect", "partial") else "pending"


def build_report(reader, student_id, chapter_code, now):
    points, answers, logs = reader.evidence(student_id, chapter_code)
    by_submission, legacy, seen = {}, {}, set()
    kps = {
        row["id"]: dict(id=kp_ext(row["id"]), title=row["title"], attempts=[],
                        explanation_only=row["assessment_mode"] == 1)
        for row in points
    }
    totals = Counter()
    for row in answers:
        kp = kps.get(row["knowledge_point_id"])
        if not kp:
            continue
        props = _object(row["props"])
        question = iv_ext(row["item_version_id"])
        asked = props.get("asked")
        if type(asked) is not bool:
            asked = {"independent": False, "question": True}.get(props.get("support"))
        support = "review" if row["source"] == 2 else practice_support(
            row["attempt_no"], row["cycle"], props.get("hint_level"),
            asked=asked, previously_answered=question in seen,
        )
        seen.add(question)
        attempt = dict(
            lesson_id=str(row["lesson_session_id"]), question_id=question, attempt=row["attempt_no"],
            at_ms=row["created_at"], stem=row["stem"], submitted=row["submitted"] or "",
            support=support, verdict=verdict_str(row["verdict"]), fields=_fields(row),
        )
        if _result(attempt) == "pending":
            started = row["started_at"]
            attempt["awaiting_review"] = started is not None and (
                row["finished_at"] is not None or now - started >= 300_000
            )
        totals[_result(attempt)] += 1
        kp["attempts"].append(attempt)
        by_submission[row["lesson_session_id"], row["submission_id"]] = attempt
        legacy.setdefault((row["lesson_session_id"], question, row["attempt_no"]), []).append(attempt)
    explained = _diagnoses(logs, by_submission, legacy)
    for kp in kps.values():
        kp["explained"] = kp["id"] in explained
        attempts = kp["attempts"]
        if attempts:
            latest = attempts[-1]
            status = _result(latest)
            cause = latest.get("diagnosis", {}).get("category")
            kp["suggestion"] = CAUSE_ADVICE.get(cause, ADVICE[status])
        else:
            status = "explained" if kp["explained"] else "untested"
            kp["suggestion"] = ADVICE[status]
        kp["status"] = status
    return dict(student_id=student_id, chapter_id=chapter_code, totals=dict(totals), points=list(kps.values()))


def _response(request: Request, student_id=None, chapter_code=None):
    def denied(status):
        return JSONResponse({"error": {"code": "report_access_denied"}}, status_code=status, headers=HEADERS)

    secret = os.getenv("AIT_REPORT_TOKEN", "")
    teacher = os.getenv("AIT_REPORT_TEACHER_ID", "")
    ids = [value.strip() for value in os.getenv("AIT_REPORT_STUDENT_IDS", "").split(",")]
    if (not re.fullmatch(r"[!-~]{32,256}", secret)
            or not all(re.fullmatch(r"[1-9][0-9]{0,17}", value) for value in [teacher, *ids])):
        return denied(403)
    supplied = request.headers.get("authorization", "")
    if not hmac.compare_digest(supplied.encode(), f"Bearer {secret}".encode()):
        return denied(401)
    service = request.app.state.service
    with report_reader(service.db_path, int(teacher), tuple(map(int, ids))) as reader:
        if not reader:
            return denied(403)
        if student_id is None:
            data = {
                "students": [{"id": key, "display_name": value} for key, value in reader.students.items()],
                "chapters": [dict(id=code, title=row["title"], subject=row["subject"])
                             for code, row in reader.chapters.items()],
            }
        else:
            code = CHAPTER_CODE if chapter_code == "ch23" else chapter_code
            if student_id not in reader.students or code not in reader.chapters:
                return denied(403)
            data = build_report(reader, student_id, code, service.now_fn())
        return JSONResponse(data, headers=HEADERS)


@router.get("/roster")
def roster(request: Request):
    return _response(request)


@router.get("/students/{student_id}/report")
def report(request: Request, student_id: str, chapter_id: str = "ch23"):
    return _response(request, student_id, chapter_id)
