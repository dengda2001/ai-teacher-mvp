"""Loopback-only MAIC-13 teacher console. Demo data lives in a disposable directory."""
import argparse
import secrets
import socket
import tempfile
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.openmaic_courses import Actor, Courses
from app.openmaic_new_book import NewBook
from app.openmaic_questions import Questions


class DemoBook(NewBook):
    def _paths(self, conn):
        return sorted(p.name for p in self.root.glob("*.html"))


def demo(root):
    chapters = {
        "01 运动与速度.html": {"speed": "平均速度", "velocity": "速度与方向", "acceleration": "加速度"},
        "02 力与运动.html": {"force": "力的合成", "inertia": "惯性", "momentum": "动量守恒"},
        "03 热学.html": {"heat": "热传递", "temperature": "温度与内能"},
        "01 代数.html": {"equations": "一元二次方程", "factor": "因式分解"},
        "02 函数.html": {"linear": "一次函数", "quadratic": "二次函数"},
    }
    for path, topics in chapters.items():
        body = "".join(f'<section id="{kp}"><h2>{title}</h2><p>观察生活中的{title}。</p>'
                       f'<article class="quiz-card" data-kp="{kp}"><p>如何理解{title}？</p>'
                       '<details class="solution"><b class="answer">示例</b></details></article></section>'
                       for kp, title in topics.items())
        (root / path).write_text(f"<main>{body}</main>")
    teacher = "陈老师"
    repo = Questions(DemoBook(root / "demo.db", root), teacher)
    for entry in repo.book.sync()["files"]:
        repo.book.approve(entry["revision"], teacher)
        for kp in chapters[entry["path"]]:
            repo.lessons.approve(repo.lessons.draft(entry["path"], kp), teacher)
    revision = repo.publish(repo.draft(chapters, actor=teacher), actor=teacher)
    paths = list(chapters)
    courses = [dict(id="mechanics", title="力学基础", subject="物理", chapters=paths[:2]),
               dict(id="thermal", title="热学基础", subject="物理", chapters=paths[2:3]),
               dict(id="math", title="代数与函数", subject="数学", chapters=paths[3:])]
    service = Courses(repo, tenant="demo", teacher=teacher, revision=revision, evidence="offline rehearsal",
                      students={"s1": "林一", "s2": "周宁", "s3": "许晨", "s4": "陈雨"}, courses=courses)
    items = [dict(course="mechanics", revision=revision, chapter=l["chapter"], kp=l["kp"])
             for l in service.catalog["mechanics"]["lessons"]]
    for student, selected in [("s1", items[:4]), ("s2", items[3:]), ("s3", items[:2])]:
        service.change(service.teacher, "assign", student, selected)
    for item in items[:2]:
        binding = dict(tenant_id="demo", student_id="s1", course_id="mechanics", course_revision=revision,
                       chapter=item["chapter"], kp_id=item["kp"], lesson_id=item["kp"])
        service.classroom(Actor("demo", "student", "s1"), item, binding=binding,
                          snapshot=dict(lesson_id=item["kp"], progress=dict(kps=[dict(id=item["kp"], status="passed")])))
    return service


def build_app(service, token, *, rehearsal=False):
    if not token:
        raise ValueError("token_required")

    def authorize(request: Request):
        if not secrets.compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {token}".encode()):
            action = request.path_params.get("action", "dashboard")
            service.reject_anonymous(action if action in ("assign", "revoke", "dashboard") else "unknown")
            raise PermissionError("unauthorized")

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(authorize)])

    @app.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"error": str(exc)}, 409)

    @app.exception_handler(PermissionError)
    async def denied(request, exc):
        return JSONResponse({"error": str(exc)}, 401 if str(exc) == "unauthorized" else 403)

    @app.get("/api/courses")
    def dashboard():
        return dict(service.dashboard(service.teacher), demo=rehearsal)

    @app.post("/api/{action}")
    def update(action: str, body: dict):
        if set(body) != {"student", "selections"}:
            raise ValueError("invalid_request")
        service.change(service.teacher, action, body["student"], body["selections"])
        return dashboard()

    app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[1] / "frontend/courses", html=True))
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true")
    mode.add_argument("--config", type=Path)
    parser.add_argument("--port", type=int, default=18092)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        if args.demo:
            service = demo(Path(directory))
        else:
            service = Courses.from_config(args.config)
        token = secrets.token_urlsafe(32)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", args.port))
            print(f"http://127.0.0.1:{sock.getsockname()[1]}/#{token}", flush=True)
            config = uvicorn.Config(build_app(service, token, rehearsal=args.demo))
            uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    main()
