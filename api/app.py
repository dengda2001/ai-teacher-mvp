"""FastAPI 应用：学生端 API/BFF 路由（JSON + 单请求 SSE）。"""
from __future__ import annotations

import json
import os
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response, StreamingResponse

from . import config as runtime_config
from . import errors as errs
from . import openmaic
from .errors import ApiError
from .llm_setup import resolve_default_components
from .service import COOKIE_NAME, BffService, TurnHandle
from .student_courses import FAILURES, UNAVAILABLE, StudentCourses
from .trace import JsonlTraceSink, resolve_trace_path
from .teacher_workbench import router as teacher_workbench_router
from .teacher_report import router as teacher_router

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _format_sse(event: dict[str, Any]) -> str:
    data = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    seq = event.get("seq")
    event_type = event.get("type")
    prefix = f"id: {seq}\n" if seq is not None else ""
    return f"{prefix}event: {event_type}\ndata: {data}\n\n"


def _stream_response(handle: TurnHandle, ping_interval_s: float, on_snapshot=None) -> StreamingResponse:
    def generator():
        index = 0
        while True:
            batch, done = handle.wait_events(index, timeout=ping_interval_s)
            if batch:
                for event in batch:
                    if on_snapshot and event.get("type") == "turn_completed" and event.get("snapshot"):
                        on_snapshot(event["snapshot"])
                    yield _format_sse(event)
                    index += 1
                continue
            if done:
                break
            yield ": ping\n\n"

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


async def _read_json(request: Request, *, allow_empty: bool = False) -> Any:
    raw = await request.body()
    if not raw or not raw.strip():
        if allow_empty:
            return {}
        raise errs.invalid_input("请求体不能为空。")
    try:
        return json.loads(raw)
    except (TypeError, UnicodeDecodeError, json.JSONDecodeError):
        raise errs.invalid_input("请求体不是合法 JSON。")


def _auth_student(request: Request, service: BffService) -> int:
    cookie = request.cookies.get(COOKIE_NAME)
    student_id = service.read_session_cookie(cookie)
    if student_id is None:
        raise errs.unauthorized()
    if service.get_student(student_id) is None:
        raise errs.unauthorized()
    return student_id


def _check_origin(request: Request, service: BffService) -> None:
    host = request.headers.get("host") or request.url.netloc
    if not service.check_origin(
        origin=request.headers.get("origin"),
        referer=request.headers.get("referer"),
        scheme=request.url.scheme,
        host=host,
    ):
        raise errs.forbidden()


def _default_components(
    *,
    mode: str | None = None,
    trace_sink: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[Any, Any, Any]:
    """兼容旧调用：按环境/模式解析默认组件，返回 (teacher, grader, planner)。"""
    resolved = resolve_default_components(mode=mode, trace_sink=trace_sink)
    return resolved.teacher, resolved.grader, resolved.planner


def create_app(
    db_path: str = "data/ch23.sqlite",
    *,
    teacher: Any = None,
    grader: Any = None,
    planner: Any = None,
    now_fn: Callable[[], int] | None = None,
    checkpointer: Any | None = None,
    graph_builder: Callable[..., Any] | None = None,
    ping_interval_s: float = 15.0,
    dev_mode: bool = True,
    demo_student_id: int = 2,
    session_secret: str | None = None,
    allowed_origins: list[str] | None = None,
    trace_path: str | None = None,
    auto_seed: bool = True,
    load_environment: bool = True,
    components: str | None = None,
    plan_language: str | None = None,
    legacy_planner_fallback: bool = False,
) -> FastAPI:
    # 支持 `uvicorn api.app:create_app --factory` 直接运行时自动读取仓库根 .env。
    if load_environment:
        runtime_config.load_env_file()
    resolved_trace_path = resolve_trace_path(trace_path)

    selection = None
    if teacher is None or grader is None or planner is None:
        sink = JsonlTraceSink(resolved_trace_path)
        resolved = resolve_default_components(
            mode=components,
            trace_sink=sink,
        )
        teacher = teacher if teacher is not None else resolved.teacher
        grader = grader if grader is not None else resolved.grader
        planner = planner if planner is not None else resolved.planner
        selection = resolved.selection

    service_kwargs: dict[str, Any] = {
        "teacher": teacher,
        "grader": grader,
        "planner": planner,
        "now_fn": now_fn,
        "checkpointer": checkpointer,
        "ping_interval_s": ping_interval_s,
        "dev_mode": dev_mode,
        "demo_student_id": demo_student_id,
        "session_secret": session_secret,
        "allowed_origins": allowed_origins,
        "trace_path": str(resolved_trace_path),
        "auto_seed": auto_seed,
    }
    if plan_language is not None:
        service_kwargs["plan_language"] = plan_language
    if legacy_planner_fallback:
        service_kwargs["legacy_planner_fallback"] = True
    if graph_builder is not None:
        service_kwargs["graph_builder"] = graph_builder
    service = BffService(db_path, **service_kwargs)

    app = FastAPI(title="AI Teacher API (M1a)", docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(teacher_router)
    app.include_router(teacher_workbench_router)
    app.state.service = service
    app.state.openmaic = openmaic.configured() if load_environment else None
    app.state.component_selection = selection
    app.state.student_courses = None
    if load_environment and (path := os.environ.get("MAIC_COURSES_CONFIG")):
        try:
            app.state.student_courses = StudentCourses(path, app.state.openmaic)
        except (*FAILURES, OSError, AttributeError):
            # A configured assignment restriction must never degrade to unrestricted rollout.
            app.state.openmaic = None

    def sync_assignment(student_id, snapshot):
        if app.state.student_courses:
            app.state.student_courses.sync(service, student_id, snapshot)

    def _teacher_headers(request: Request) -> dict[str, str] | None:
        if request.url.path.startswith("/api/teacher/"):
            return {"Cache-Control": "private, no-store", "Vary": "Authorization"}
        return None

    @app.exception_handler(ApiError)
    async def _api_error_handler(request: Request, exc: ApiError):
        return JSONResponse(
            status_code=exc.status,
            content=exc.envelope(),
            headers=_teacher_headers(request),
        )

    @app.exception_handler(Exception)
    async def _unexpected_error_handler(request: Request, exc: Exception):
        error = errs.internal_error()
        return JSONResponse(
            status_code=error.status,
            content=error.envelope(),
            headers=_teacher_headers(request),
        )

    @app.post("/api/auth/dev-login")
    async def dev_login(request: Request):
        if not service.dev_mode:
            raise errs.forbidden("dev 登录仅在开发环境可用。")
        _check_origin(request, service)
        await _read_json(request, allow_empty=True)
        student = service.get_student(service.demo_student_id)
        if student is None:
            raise errs.internal_error("demo 学生不存在。")
        me = {
            "student_id": str(service.demo_student_id),
            "display_name": str(student.get("display_name") or ""),
        }
        cookie = service.make_session_cookie(service.demo_student_id)
        response = JSONResponse(content=me)
        response.set_cookie(
            key=COOKIE_NAME,
            value=cookie,
            max_age=7 * 24 * 3600,
            path="/",
            httponly=True,
            samesite="Lax",
            secure=os.environ.get("AIT_COOKIE_SECURE") == "1",
        )
        return response

    @app.post("/api/auth/logout")
    async def logout(request: Request):
        _check_origin(request, service)
        response = Response(status_code=204)
        response.delete_cookie(
            key=COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="Lax",
            secure=os.environ.get("AIT_COOKIE_SECURE") == "1",
        )
        return response

    @app.get("/api/me")
    async def me(request: Request):
        student_id = _auth_student(request, service)
        return JSONResponse(content=service.me(student_id))

    @app.get("/api/my-courses")
    async def my_courses(request: Request):
        student_id = _auth_student(request, service)
        courses = app.state.student_courses
        result = await run_in_threadpool(courses.listing, service, student_id) if courses else UNAVAILABLE
        return JSONResponse(content=result, headers={"Cache-Control": "private, no-store"})

    @app.get("/api/my-courses/lesson")
    async def assigned_lesson(request: Request):
        student_id = _auth_student(request, service)
        courses = app.state.student_courses
        if not courses:
            raise errs.forbidden()
        result = await run_in_threadpool(courses.lesson, service, student_id, dict(request.query_params))
        return JSONResponse(content=result, headers={"Cache-Control": "private, no-store"})

    @app.get("/api/chapters")
    async def chapters(request: Request):
        student_id = _auth_student(request, service)
        return JSONResponse(content=service.chapters(student_id))

    @app.post("/api/lessons")
    async def open_lesson(request: Request):
        student_id = _auth_student(request, service)
        _check_origin(request, service)
        body = await _read_json(request, allow_empty=True)
        if not isinstance(body, dict):
            raise errs.invalid_input("请求体必须是 JSON 对象。")
        chapter_id = body.get("chapter_id")
        options = dict(remedial=body.get("remedial", False), resume_only=body.get("resume_only", False))
        if "assignment" in body:
            courses = app.state.student_courses
            if not courses:
                raise errs.forbidden()
            result = await run_in_threadpool(
                courses.open_lesson, service, student_id, chapter_id, body["assignment"], **options
            )
        else:
            result = service.open_lesson(student_id, chapter_id, **options)
        return JSONResponse(content=result)

    @app.post("/api/lessons/{lesson_id}/turn")
    async def turn(request: Request, lesson_id: str):
        student_id = _auth_student(request, service)
        _check_origin(request, service)
        body = await _read_json(request)
        handle = service.dispatch_turn(student_id, lesson_id, body)
        return _stream_response(handle, service.ping_interval_s, lambda snap: sync_assignment(student_id, snap))

    @app.post("/api/lessons/{lesson_id}/regrade")
    async def regrade(request: Request, lesson_id: str):
        student_id = _auth_student(request, service)
        _check_origin(request, service)
        body = await _read_json(request)
        submission_id = body.get("submission_id") if isinstance(body, dict) else None
        if not isinstance(submission_id, str) or not submission_id.strip():
            raise errs.invalid_input("缺少 submission_id。", field="submission_id")
        snapshot = await run_in_threadpool(service.regrade, student_id, lesson_id, submission_id)
        if app.state.student_courses:
            await run_in_threadpool(sync_assignment, student_id, snapshot)
        return JSONResponse(content=snapshot)

    @app.api_route("/api/lessons/{lesson_id}/openmaic", methods=["GET", "POST"])
    async def classroom(request: Request, lesson_id: str):
        student_id = _auth_student(request, service)
        body = None
        if request.method == "POST":
            _check_origin(request, service)
            body = await _read_json(request)
            if not isinstance(body, dict):
                raise errs.invalid_input("无效课堂事件。")
        gateway = app.state.openmaic
        result = await run_in_threadpool(gateway.request, service, student_id, lesson_id, body) if gateway else {"available": False}
        return JSONResponse(content=result, headers={"Cache-Control": "private, no-store"})

    @app.get("/api/lessons/{lesson_id}/state")
    async def state(request: Request, lesson_id: str):
        student_id = _auth_student(request, service)
        snapshot = service.get_state(student_id, lesson_id)
        if app.state.student_courses:
            await run_in_threadpool(sync_assignment, student_id, snapshot)
        return JSONResponse(content=snapshot)

    @app.get("/api/trace")
    async def trace(request: Request, n: int = 50):
        _auth_student(request, service)
        limit = max(1, min(int(n), 500))
        return JSONResponse(content=service.read_trace(limit))

    return app
