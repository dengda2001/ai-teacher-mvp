"""HTTP 适配层 —— 把 `step()` 状态机暴露成前端可用的 JSON API。

设计边界（见 .trellis/tasks/12-02-m1-loop/design.md）：
- `loop.py` 保持纯粹，只做状态推进、返回 action。
- 前端特有的事（visuals 富化、静态文件、trace 读取、错误 JSON 化）都在这里。

启动：
    python3 -m agent.web            # http://127.0.0.1:8000/
    python3 -m agent.web --port 9000
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from agent.grade_adapter import RuleGrader            # noqa: E402
from agent.llm import StubTeacher                     # noqa: E402
from agent.loop import COURSE, Ctx, Store, Trace, step  # noqa: E402

TRACE_PATH = os.path.join(ROOT, "trace.jsonl")
LESSON_STRUCT_PATH = os.path.join(ROOT, "data", "lesson_struct.json")
DEMO_STUDENT = "demo_001"
# 允许跨域的前端 origin（开发 Vite dev server）；生产用 AIT_CORS_ORIGINS 覆盖
_CORS_ORIGINS = frozenset(
    o.strip() for o in os.environ.get(
        "AIT_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",") if o.strip()
)
_LOCK = threading.Lock()
_TEACHER = StubTeacher()
_GRADER = RuleGrader()
_TRACE = Trace(TRACE_PATH)


def _load_lesson_struct() -> dict:
    """结构化讲义（scripts/extract_lesson_struct.py 产物）：{anchor: [block,...]}。"""
    try:
        with open(LESSON_STRUCT_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


_LESSON = _load_lesson_struct()


# ---------------------------------------------------------------- 业务逻辑

def _new_store() -> Store:
    return Store()


def _ensure_outline(store: Store) -> None:
    """确保 demo 学生有本课的大纲快照。

    ch23.sqlite 预置的 outline 行属于 synth_001；demo 学生没有行时，
    按已有模板（同 course 的 seq/kp_id/threshold）物化一份 pending 快照。
    """
    cnt = store.con.execute(
        "SELECT COUNT(*) c FROM outline WHERE student_id=? AND course_id=?",
        (DEMO_STUDENT, COURSE),
    ).fetchone()["c"]
    if cnt:
        return
    tmpl = store.con.execute(
        "SELECT seq, kp_id, threshold FROM outline WHERE course_id=? "
        "GROUP BY seq ORDER BY seq",
        (COURSE,),
    ).fetchall()
    for r in tmpl:
        store.con.execute(
            "INSERT OR IGNORE INTO outline(student_id,course_id,seq,kp_id,threshold,status) "
            "VALUES(?,?,?,?,?,'pending')",
            (DEMO_STUDENT, COURSE, r["seq"], r["kp_id"], r["threshold"]),
        )
    if not tmpl:
        # 兜底：DB 里没有任何模板时，用仓库内的 data/outline.json
        try:
            with open(os.path.join(ROOT, "data", "outline.json"), encoding="utf-8") as f:
                nodes = json.load(f).get("nodes", [])
        except (OSError, json.JSONDecodeError):
            nodes = []
        for n in nodes:
            store.con.execute(
                "INSERT OR IGNORE INTO outline(student_id,course_id,seq,kp_id,threshold,status) "
                "VALUES(?,?,?,?,?,'pending')",
                (DEMO_STUDENT, COURSE, n.get("seq"), n.get("kp_id"),
                 n.get("threshold", 0.8)),
            )
    store.con.commit()


def _visuals_for(store: Store, kp_id: str | None) -> list[dict]:
    if not kp_id:
        return []
    rows = store.con.execute(
        "SELECT id,kind,description,path FROM visual WHERE kp_id=? ORDER BY ordinal",
        (kp_id,),
    ).fetchall()
    out = []
    for r in rows:
        path = r["path"] or ""
        ext = os.path.splitext(path)[1].lower()
        # kind 以文件扩展名为准（DB 里可能把 .html 也标成 svg）
        kind = "html" if ext in (".html", ".htm") else "svg"
        out.append({
            "id": r["id"],
            "kind": kind,
            "desc": r["description"] or "",
            "url": "/assets/" + os.path.basename(path),
        })
    return out


def _outline(store: Store) -> list[dict]:
    rows = store.con.execute(
        "SELECT o.seq, o.kp_id, o.threshold, o.status, k.anchor, k.title "
        "FROM outline o JOIN knowledge_point k ON k.kp_id=o.kp_id "
        "WHERE o.student_id=? AND o.course_id=? ORDER BY o.seq",
        (DEMO_STUDENT, COURSE),
    ).fetchall()
    out = []
    for r in rows:
        out.append({
            "seq": r["seq"],
            "kp_id": r["kp_id"],
            "anchor": r["anchor"],
            "title": r["title"],
            "threshold": r["threshold"],
            "status": r["status"],
            "level": round(store.mastery(DEMO_STUDENT, r["kp_id"]), 4),
        })
    return out


def create_session() -> dict:
    with _LOCK:
        store = _new_store()
        try:
            _ensure_outline(store)
            sid = store.new_session(DEMO_STUDENT, COURSE)
        finally:
            store.con.close()
    return {"sid": sid, "student_id": DEMO_STUDENT, "course_id": COURSE}


def reset_session() -> dict:
    """重新开始：清 demo 学生的作答/掌握度，重置大纲，开新会话。"""
    with _LOCK:
        store = _new_store()
        try:
            _ensure_outline(store)
            store.con.execute("DELETE FROM answer WHERE student_id=?", (DEMO_STUDENT,))
            store.con.execute("DELETE FROM mastery WHERE student_id=?", (DEMO_STUDENT,))
            store.con.execute(
                "UPDATE outline SET status='pending' WHERE student_id=? AND course_id=?",
                (DEMO_STUDENT, COURSE),
            )
            store.con.commit()
            sid = store.new_session(DEMO_STUDENT, COURSE)
        finally:
            store.con.close()
    return {"sid": sid, "student_id": DEMO_STUDENT, "course_id": COURSE}


def get_state(sid: str) -> dict:
    store = _new_store()
    try:
        _ensure_outline(store)
        sess = store.session(sid)
        kp_id = sess["kp_id"]
        threshold = None
        if sess["seq"] is not None:
            row = store.node_at(DEMO_STUDENT, COURSE, sess["seq"])
            threshold = row["threshold"] if row else None
        return {
            "sid": sid,
            "student_id": DEMO_STUDENT,
            "phase": sess["phase"],
            "kp_id": kp_id,
            "seq": sess["seq"],
            "level": round(store.mastery(DEMO_STUDENT, kp_id), 4) if kp_id else 0.0,
            "threshold": threshold,
            "outline": _outline(store),
        }
    finally:
        store.con.close()


def do_step(sid: str, event: dict) -> dict:
    with _LOCK:
        store = _new_store()
        try:
            _ensure_outline(store)
            ctx = Ctx(store=store, teacher=_TEACHER, grader=_GRADER,
                      trace=_TRACE, student_id=DEMO_STUDENT, course_id=COURSE)
            action = step(ctx, sid, event)
            # explain 时附带该知识点的图示与结构化讲义（后加内容/动画不改契约）
            if action.get("type") == "explain":
                sess = store.session(sid)
                kp = store.kp(sess["kp_id"]) if sess["kp_id"] else None
                action["visuals"] = _visuals_for(store, sess["kp_id"])
                action["blocks"] = _LESSON.get(kp["anchor"], []) if kp else []
            else:
                action.setdefault("visuals", [])
            return action
        finally:
            store.con.close()


def get_trace(n: int = 60) -> list[dict]:
    if not os.path.exists(TRACE_PATH):
        return []
    try:
        with open(TRACE_PATH, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    out = []
    for line in lines[-n:]:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "ai-teacher/0.1"

    def log_message(self, format, *args):  # 静默默认日志
        pass

    # -- 输出工具 --
    def _cors(self):
        origin = self.headers.get("Origin")
        if origin and origin in _CORS_ORIGINS:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "86400")

    def _send(self, status: int, body: bytes, ctype: str):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _json(self, status: int, payload):
        self._send(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw or b"{}")
        except json.JSONDecodeError as e:
            raise ValueError(f"invalid json: {e}") from e
        if not isinstance(data, dict):
            raise ValueError("json body must be an object")
        return data

    # -- 路由 --
    def do_GET(self):
        try:
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/api/state":
                sid = (q.get("sid") or [""])[0]
                if not sid:
                    self._json(400, {"error": "sid required"})
                    return
                self._json(200, get_state(sid))
            elif u.path == "/api/trace":
                try:
                    n = int((q.get("n") or ["60"])[0])
                except (TypeError, ValueError):
                    n = 60
                self._json(200, get_trace(n))
            elif u.path == "/api/visuals":
                kp_id = (q.get("kp_id") or [""])[0]
                store = _new_store()
                try:
                    self._json(200, _visuals_for(store, kp_id))
                finally:
                    store.con.close()
            else:
                self._json(404, {"error": "not found"})
        except KeyError:
            self._json(404, {"error": "session not found"})
        except Exception as e:  # noqa: BLE001
            self._json(500, {"error": str(e)})

    def do_POST(self):
        try:
            u = urlparse(self.path)
            if u.path == "/api/session":
                self._json(200, create_session())
            elif u.path == "/api/reset":
                self._json(200, reset_session())
            elif u.path == "/api/step":
                body = self._read_json()
                sid = body.get("sid") or ""
                event = body.get("event") or {}
                if not sid:
                    self._json(400, {"error": "sid required"})
                    return
                if not isinstance(event, dict) or not event.get("type"):
                    self._json(400, {"error": "event.type required"})
                    return
                self._json(200, do_step(sid, event))
            else:
                self._json(404, {"error": "not found"})
        except ValueError as e:
            self._json(400, {"error": str(e)})
        except KeyError:
            self._json(404, {"error": "session not found"})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._json(500, {"error": str(e)})


def make_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    return srv


def main(argv=None):
    ap = argparse.ArgumentParser(description="ai-teacher-mvp 前端 demo 服务")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args(argv)
    srv = make_server(a.host, a.port)
    print(f"AI 教师 demo 已启动： http://{a.host}:{a.port}/  （Ctrl+C 停止）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
