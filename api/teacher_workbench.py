"""Teacher workbench API: audit queue/write, students overview, content library.

Shares the T21 Bearer credential and AIT_REPORT_* configuration; reviewer identity
is AIT_REPORT_TEACHER_ID (must be an active admin). Every response is private
and uncached. AI question generation has no backend endpoint yet.
"""
from __future__ import annotations

import json
import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.content_review import ReviewError, apply_review_action
from app.seed import CHAPTER_CODE
from infra.sqlite.teacher_workbench import SourceUnavailable, teacher_reader
from .errors import ApiError
from .teacher_auth import HEADERS, bearer_matches, load_credentials
from .view import input_spec_from_item

router = APIRouter(prefix="/api/teacher")
_ITEM_ID_RE = re.compile(r"[1-9][0-9]{0,17}")


def _credentials(request: Request):
    creds = load_credentials()
    if creds is None:
        raise ApiError("forbidden", "教师访问未启用或授权配置无效。", status=403)
    if not bearer_matches(request, creds.token):
        raise ApiError("unauthorized", "教师访问凭据无效或缺失。", status=401)
    return creds


def _chapter_code(value: str | None) -> str | None:
    if value is None:
        return None
    return CHAPTER_CODE if value == "ch23" else value


def _item_version_id(raw: str) -> int:
    text = raw[3:] if raw.startswith("iv_") else raw
    if not _ITEM_ID_RE.fullmatch(text):
        raise ApiError(
            "invalid_input", "题目版本编号格式不合法。", status=400,
            details={"field": "item_version_id"},
        )
    return int(text)


def _enrich_detail(detail: dict) -> dict:
    try:
        detail["input_spec"] = input_spec_from_item(detail)
    except Exception:  # noqa: BLE001 - never fail teacher detail on a legacy spec
        detail["input_spec"] = {"kind": "unknown"}
    return detail


def _reader_or_error(service, creds):
    return teacher_reader(service.db_path, creds.teacher_id)


@router.get("/students")
def students_overview(request: Request):
    creds = _credentials(request)
    service = request.app.state.service
    with _reader_or_error(service, creds) as reader:
        if reader is None:
            raise ApiError("forbidden", "当前账号无权访问教师数据。", status=403)
        data = reader.student_overview(creds.student_ids, service.now_fn())
        return JSONResponse(data, headers=HEADERS)


@router.get("/content/chapters")
def content_chapters(request: Request):
    creds = _credentials(request)
    service = request.app.state.service
    with _reader_or_error(service, creds) as reader:
        if reader is None:
            raise ApiError("forbidden", "当前账号无权访问教师数据。", status=403)
        return JSONResponse({"chapters": reader.published_chapters()}, headers=HEADERS)


@router.get("/content/chapters/{chapter_code}")
def content_chapter(request: Request, chapter_code: str):
    creds = _credentials(request)
    service = request.app.state.service
    with _reader_or_error(service, creds) as reader:
        if reader is None:
            raise ApiError("forbidden", "当前账号无权访问教师数据。", status=403)
        data = reader.chapter_content(_chapter_code(chapter_code))
        if data is None:
            raise ApiError("chapter_not_found", "章节不存在或尚未发布。", status=404)
        return JSONResponse(data, headers=HEADERS)


@router.get("/content/chapters/{chapter_code}/source")
def content_chapter_source(request: Request, chapter_code: str):
    creds = _credentials(request)
    service = request.app.state.service
    with _reader_or_error(service, creds) as reader:
        if reader is None:
            raise ApiError("forbidden", "当前账号无权访问教师数据。", status=403)
        try:
            data = reader.chapter_source(_chapter_code(chapter_code))
        except SourceUnavailable as exc:
            raise ApiError("source_unavailable", str(exc), status=404)
        if data is None:
            raise ApiError("chapter_not_found", "章节不存在或尚未发布。", status=404)
        return JSONResponse(data, headers=HEADERS)


@router.get("/content/items/{item_version_id}")
def content_item(request: Request, item_version_id: str):
    creds = _credentials(request)
    service = request.app.state.service
    iv_id = _item_version_id(item_version_id)
    with _reader_or_error(service, creds) as reader:
        if reader is None:
            raise ApiError("forbidden", "当前账号无权访问教师数据。", status=403)
        detail = reader.item_detail(iv_id)
        if detail is None:
            raise ApiError("item_not_found", "题目不存在或所在章节未发布。", status=404)
        return JSONResponse(_enrich_detail(detail), headers=HEADERS)


@router.get("/audit/queue")
def audit_queue(
    request: Request,
    chapter_code: str | None = None,
    chapter_id: str | None = None,
):
    creds = _credentials(request)
    service = request.app.state.service
    code = _chapter_code(chapter_code or chapter_id)
    with _reader_or_error(service, creds) as reader:
        if reader is None:
            raise ApiError("forbidden", "当前账号无权访问教师数据。", status=403)
        try:
            data = reader.audit_queue(code)
        except LookupError:
            raise ApiError("chapter_not_found", "章节不存在或尚未发布。", status=404)
        return JSONResponse(data, headers=HEADERS)


@router.post("/audit/items/{item_version_id}/review")
async def audit_review(request: Request, item_version_id: str):
    creds = _credentials(request)
    service = request.app.state.service
    iv_id = _item_version_id(item_version_id)
    try:
        body = json.loads(await request.body())
    except (ValueError, UnicodeDecodeError):
        raise ApiError("invalid_input", "请求体不是合法 JSON。", status=400)
    if not isinstance(body, dict):
        raise ApiError("invalid_input", "请求体必须是 JSON 对象。", status=400)
    allowed_fields = {
        "action", "note", "expected_status", "expected_review_id", "request_id",
    }
    extra = sorted(set(body) - allowed_fields)
    if extra:
        raise ApiError(
            "invalid_input", f"请求包含未知字段：{', '.join(extra)}", status=400,
            details={"field": extra[0]},
        )
    action = body.get("action")
    if not isinstance(action, str):
        raise ApiError("invalid_input", "缺少审核动作。", status=400, details={"field": "action"})
    note = body.get("note")
    expected_status = body.get("expected_status")
    expected_review_id = body.get("expected_review_id")
    request_id = body.get("request_id")
    try:
        result = apply_review_action(
            service.db_path,
            teacher_id=creds.teacher_id,
            item_version_id=iv_id,
            action=action,
            note=note,
            expected_status=expected_status,
            expected_review_id=expected_review_id,
            request_id=request_id,
            now_ms=service.now_fn(),
        )
    except ReviewError as exc:
        raise ApiError(exc.code, exc.message, status=exc.status, details=exc.details)
    with _reader_or_error(service, creds) as reader:
        if reader is None:
            raise ApiError("forbidden", "当前账号无权访问教师数据。", status=403)
        detail = reader.item_detail(iv_id)
        if detail is None:
            raise ApiError("item_not_found", "题目不存在或所在章节未发布。", status=404)
        payload = {
            "replayed": bool(result.get("replayed")),
            "review_id": result.get("review_id"),
            "item": _enrich_detail(detail),
        }
        if "kp" in result:
            payload["kp"] = result["kp"]
        return JSONResponse(payload, headers=HEADERS)


@router.get("/audit/items/{item_version_id}/history")
def audit_history(request: Request, item_version_id: str):
    creds = _credentials(request)
    service = request.app.state.service
    iv_id = _item_version_id(item_version_id)
    with _reader_or_error(service, creds) as reader:
        if reader is None:
            raise ApiError("forbidden", "当前账号无权访问教师数据。", status=403)
        detail = reader.item_detail(iv_id)
        if detail is None:
            raise ApiError("item_not_found", "题目不存在或所在章节未发布。", status=404)
        return JSONResponse(
            {"item_version_id": iv_id, "history": reader.history(iv_id)},
            headers=HEADERS,
        )
