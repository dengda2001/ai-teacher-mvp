"""错误模型：ApiError + HTTP ErrorResponse 信封。"""
from __future__ import annotations

from typing import Any


class ApiError(Exception):
    """贯穿适配层的结构化错误（HTTP 非 2xx 或流内 error 事件）。"""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        retryable: bool = False,
        retry_after_ms: int | None = None,
        details: dict[str, Any] | None = None,
        snapshot: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retryable = retryable
        self.retry_after_ms = retry_after_ms
        self.details = details
        self.snapshot = snapshot

    def error_obj(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "retryable": self.retryable,
        }
        if self.retry_after_ms is not None:
            data["retry_after_ms"] = self.retry_after_ms
        if self.details:
            data["details"] = self.details
        return data

    def envelope(self) -> dict[str, Any]:
        body: dict[str, Any] = {"error": self.error_obj()}
        if self.snapshot is not None:
            body["snapshot"] = self.snapshot
        return body


def unauthorized(message: str = "请先登录。") -> ApiError:
    return ApiError("unauthorized", message, status=401, retryable=False)


def forbidden(message: str = "无权限执行此操作。") -> ApiError:
    return ApiError("forbidden", message, status=403, retryable=False)


def lesson_not_found(message: str = "课次不存在。") -> ApiError:
    return ApiError("lesson_not_found", message, status=404, retryable=False)


def insufficient_credit(message: str = "课时不足，请联系管理员充值。") -> ApiError:
    return ApiError("insufficient_credit", message, status=402, retryable=False)


def chapter_complete(message: str = "本章已完成。") -> ApiError:
    return ApiError("chapter_complete", message, status=409, retryable=False)


def chapter_not_available(message: str = "当前章节暂不可开课。") -> ApiError:
    return ApiError("chapter_not_available", message, status=409, retryable=False)


def version_conflict(
    snapshot: dict[str, Any], message: str = "页面不是最新状态，已为你刷新。"
) -> ApiError:
    return ApiError(
        "version_conflict",
        message,
        status=409,
        retryable=False,
        snapshot=snapshot,
    )


def turn_in_progress(
    *, message: str = "老师正在讲解，请稍候。", retry_after_ms: int = 400
) -> ApiError:
    return ApiError(
        "turn_in_progress",
        message,
        status=409,
        retryable=True,
        retry_after_ms=retry_after_ms,
    )


def action_not_allowed(message: str = "当前不能执行这个操作。") -> ApiError:
    return ApiError("action_not_allowed", message, status=400, retryable=False)


def invalid_input(
    message: str = "输入不合法。", *, field: str | None = None
) -> ApiError:
    details = {"field": field} if field is not None else None
    return ApiError(
        "invalid_input", message, status=400, retryable=False, details=details
    )


def rate_limited(retry_after_ms: int = 1000) -> ApiError:
    return ApiError(
        "rate_limited",
        "操作太频繁，请稍后再试。",
        status=429,
        retryable=True,
        retry_after_ms=retry_after_ms,
    )


def internal_error(message: str = "服务暂时不可用，请稍后再试。") -> ApiError:
    return ApiError("internal_error", message, status=500, retryable=True)
