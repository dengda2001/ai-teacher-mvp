"""Shared Bearer credential checks for teacher-only endpoints.

Reuses the T21 configuration: AIT_REPORT_TOKEN (32–256 printable ASCII),
AIT_REPORT_TEACHER_ID (active admin), AIT_REPORT_STUDENT_IDS (authorized students).
"""
from __future__ import annotations

import hmac
import os
import re
from dataclasses import dataclass

from fastapi import Request
from fastapi.responses import JSONResponse

HEADERS = {"Cache-Control": "private, no-store", "Vary": "Authorization"}


@dataclass(frozen=True)
class TeacherCredentials:
    token: str
    teacher_id: int
    student_ids: tuple[int, ...]


def load_credentials() -> TeacherCredentials | None:
    secret = os.getenv("AIT_REPORT_TOKEN", "")
    teacher = os.getenv("AIT_REPORT_TEACHER_ID", "")
    ids = [value.strip() for value in os.getenv("AIT_REPORT_STUDENT_IDS", "").split(",")]
    if (not re.fullmatch(r"[!-~]{32,256}", secret)
            or not all(re.fullmatch(r"[1-9][0-9]{0,17}", value) for value in [teacher, *ids])):
        return None
    return TeacherCredentials(secret, int(teacher), tuple(int(value) for value in ids))


def bearer_matches(request: Request, token: str) -> bool:
    supplied = request.headers.get("authorization", "")
    return hmac.compare_digest(supplied.encode(), f"Bearer {token}".encode())


def denied_response(status: int) -> JSONResponse:
    code = "unauthorized" if status == 401 else "forbidden"
    message = "教师访问凭据无效或缺失。" if status == 401 else "当前账号无权访问教师数据。"
    return JSONResponse(
        {"error": {"code": code, "message": message, "retryable": False}},
        status_code=status,
        headers=HEADERS,
    )
