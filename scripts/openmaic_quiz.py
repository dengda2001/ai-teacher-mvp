"""Loopback-only ephemeral store for one isolated native Quiz rehearsal."""
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import secrets
import sys

from app.openmaic_quiz import QUESTIONS, QuizPreview

ORIGIN = "http://127.0.0.1:3101"


def fixture():
    title = "电热效应 · 课堂练习"
    plan = dict(status="validated", upstream_snapshot="de331b9dcccf62d51475637292b091ef61f2c6c3",
                title=title, role="quiz", kp_id="heat", segment_id="preview-quiz",
                scene=dict(type="quiz", title=title, order=1, id="preview-quiz", actions=[],
                           content=dict(type="quiz", questions=QUESTIONS)))
    return dict(contractVersion="0.35.0", courses=[dict(course_id="physics_heat", status="preview",
                                                       source=dict(path="quiz-preview-v1"), plans=[plan])])


def serve(directory):
    course, = json.loads((directory / "runtime.json").read_text())
    scene, = course["segments"]
    assert course["source"]["path"] == "quiz-preview-v1" and scene["type"] == "quiz"
    token = secrets.token_urlsafe()
    preview = QuizPreview("preview-student", course["id"], scene["runtimeScene"], "heat-v1")

    class Handler(BaseHTTPRequestHandler):
        def reply(self, code, data=None):
            self.send_response(code)
            self.send_header("Access-Control-Allow-Origin", ORIGIN)
            self.send_header("Access-Control-Allow-Headers", "authorization, content-type")
            self.send_header("Access-Control-Allow-Methods", "POST")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if data is not None:
                self.wfile.write(json.dumps(data).encode())

        def do_OPTIONS(self):
            self.reply(204)

        def do_POST(self):
            if (self.path != "/quiz" or self.headers.get("Origin") != ORIGIN
                    or not secrets.compare_digest(self.headers.get("Authorization", "").encode(),
                                                  ("Bearer " + token).encode())):
                return self.reply(403)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 16384:
                    raise ValueError
                event = json.loads(self.rfile.read(size))
                result = preview.event("preview-student", event)
            except (ValueError, RecursionError):
                return self.reply(400)
            self.reply(200, result)

    with HTTPServer(("127.0.0.1", 3097), Handler) as server:
        print(token, flush=True)
        server.serve_forever()


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(json.dumps(fixture(), ensure_ascii=False))
    else:
        serve(Path(sys.argv[1]))
