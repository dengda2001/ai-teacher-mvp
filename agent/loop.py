"""M1 状态机 —— 服务端驱动，一次请求推进一格。

设计前提（dd 2026-12-01）：
    产品形态是前端页面 + 部署服务器，不是 CLI。
    → 进程无状态，所有状态只在 DB。
    → loop 不能是 while 跑到底，必须能停在「等学生输入」。

两种驱动方式，同一份代码：
    step(ctx, event)  —— 生产用。一个 HTTP 请求推进一格，返回一个 action 给前端渲染。
    run(ctx, ...)     —— eval 用。循环调 step 直到 done。

action 是前端渲染协议，例如：
    {"type": "explain",       "kp": "...", "text": "..."}
    {"type": "ask_example",   "example_id": "...", "question": "...", "hints": [...]}
    {"type": "ask_question",  "q_id": "...", "question": "...", "kind": "numeric"}
    {"type": "feedback",      "correct": true, "detail": "...", "solution": "..."}
    {"type": "node_done",     "kp": "...", "level": 0.83}
    {"type": "done",          "summary": {...}}
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Protocol

DB = os.path.join(os.path.dirname(__file__), "..", "data", "ch23_legacy.sqlite")
TRACE = os.path.join(os.path.dirname(__file__), "..", "trace.jsonl")

COURSE = "physics_ch23"

MAX_ATTEMPTS_PER_KP = 3     # 同一知识点最多做几道题
MAX_REPLANS = 1             # 同一知识点最多重讲几次
MAX_STEPS = 500             # 全局硬上限，防死循环

# 允许写入 session 的列白名单（save_session 只拼接这里的列名，防注入）
_SESSION_COLS = frozenset({
    "phase", "kp_id", "seq", "example_idx", "question_idx",
    "current_q_id", "attempts", "replans",
})


# ---------------------------------------------------------------- 接口

class Teacher(Protocol):
    def explain(self, kp_title: str, material: dict) -> str: ...
    def feedback(self, q: dict, submitted: str, correct: bool) -> str: ...


class Grader(Protocol):
    def __call__(self, q: dict, submitted: str) -> dict: ...


class Trace:
    def __init__(self, path: str = TRACE):
        self.path = path
        self.turn = 0
        try:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            with open(self.path, "w", encoding="utf-8"):
                pass
        except OSError as e:
            raise RuntimeError(f"cannot open trace file {self.path}: {e}") from e

    def log(self, event: str, **fields):
        self.turn += 1
        rec = {"turn": self.turn, "event": event, "t": round(time.time(), 3), **fields}
        try:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError as e:
            raise RuntimeError(f"cannot append trace {self.path}: {e}") from e
        return rec


# ---------------------------------------------------------------- Store

class Store:
    def __init__(self, path: str = DB):
        self.con = sqlite3.connect(path)
        self.con.row_factory = sqlite3.Row

    # --- session ---
    def new_session(self, student_id: str, course_id: str = COURSE) -> str:
        sid = uuid.uuid4().hex[:12]
        self.con.execute(
            "INSERT INTO session(session_id,student_id,course_id,phase) VALUES(?,?,?,'start')",
            (sid, student_id, course_id))
        self.con.commit()
        return sid

    def session(self, sid: str) -> sqlite3.Row:
        r = self.con.execute("SELECT * FROM session WHERE session_id=?", (sid,)).fetchone()
        if r is None:
            raise KeyError(f"no such session: {sid}")
        return r

    def save_session(self, sid: str, **fields):
        fields = {k: v for k, v in fields.items() if k in _SESSION_COLS}
        if not fields:
            return
        sets = ", ".join(f"{k}=?" for k in fields)
        self.con.execute(
            f"UPDATE session SET {sets}, updated_at=datetime('now') WHERE session_id=?",
            (*fields.values(), sid))

    # --- outline ---
    def node_at(self, student_id: str, course_id: str, seq: int):
        return self.con.execute(
            "SELECT * FROM outline WHERE student_id=? AND course_id=? AND seq=?",
            (student_id, course_id, seq)).fetchone()

    def next_pending(self, student_id: str, course_id: str, after_seq: int = 0):
        return self.con.execute(
            "SELECT * FROM outline WHERE student_id=? AND course_id=? "
            "AND status='pending' AND seq>? ORDER BY seq LIMIT 1",
            (student_id, course_id, after_seq)).fetchone()

    def mark(self, student_id: str, course_id: str, seq: int, status: str):
        self.con.execute(
            "UPDATE outline SET status=? WHERE student_id=? AND course_id=? AND seq=?",
            (status, student_id, course_id, seq))

    # --- 内容 ---
    def kp(self, kp_id: str):
        return self.con.execute(
            "SELECT * FROM knowledge_point WHERE kp_id=?", (kp_id,)).fetchone()

    def material(self, kp_id: str) -> dict:
        """按需回填：只取当前节点的素材，不塞整章。"""
        con = self.con
        return {
            "lesson_blocks": [dict(r) for r in con.execute(
                "SELECT kind,text,tex FROM lesson_block WHERE kp_id=? ORDER BY ordinal",
                (kp_id,))],
            "equations": [dict(r) for r in con.execute(
                "SELECT text FROM equation WHERE kp_id=? ORDER BY ordinal", (kp_id,))],
            "examples": [dict(r) for r in con.execute(
                "SELECT id,question,answer,steps FROM example WHERE kp_id=? ORDER BY ordinal",
                (kp_id,))],
            "questions": [dict(r) for r in con.execute(
                "SELECT q_id,question,answer,kind,gradeable,sub_parts "
                "FROM question WHERE kp_id=?", (kp_id,))],
        }

    def formulas(self) -> list[dict]:
        """公式工具：全章汇总，不是大纲节点。前端按需调。"""
        return [dict(r) for r in self.con.execute(
            "SELECT text FROM equation WHERE kp_id LIKE '%formula-sheet' ORDER BY ordinal")]

    # --- 作答与掌握度 ---
    def record_answer(self, student_id: str, q_id: str, submitted: str,
                      correct: bool, source: str, time_s: float):
        self.con.execute(
            "INSERT INTO answer(student_id,q_id,submitted,correct,score,time_s,source) "
            "VALUES(?,?,?,?,?,?,?)",
            (student_id, q_id, submitted, int(correct),
             1.0 if correct else 0.0, time_s, source))

    def mastery(self, student_id: str, kp_id: str) -> float:
        r = self.con.execute(
            "SELECT level FROM mastery WHERE student_id=? AND kp_id=?",
            (student_id, kp_id)).fetchone()
        return r["level"] if r else 0.0

    def refresh_mastery(self, student_id: str, kp_id: str) -> float:
        """level = 练习题正确数 / 练习题尝试数。例题不计入（dd 2026-12-01）。"""
        row = self.con.execute(
            "SELECT COUNT(*) n, COALESCE(SUM(a.correct),0) c FROM answer a "
            "JOIN question q ON q.q_id = a.q_id "
            "WHERE a.student_id=? AND q.kp_id=? AND a.source='question'",
            (student_id, kp_id)).fetchone()
        n = row["n"] or 0
        level = (row["c"] / n) if n else 0.0
        self.con.execute(
            "INSERT INTO mastery(student_id,kp_id,level,attempts,updated_at) "
            "VALUES(?,?,?,?,datetime('now')) "
            "ON CONFLICT(student_id,kp_id) DO UPDATE SET level=excluded.level, "
            "attempts=excluded.attempts, updated_at=excluded.updated_at",
            (student_id, kp_id, level, n))
        return level

    def commit(self):
        self.con.commit()


# ---------------------------------------------------------------- 事件

class Event(Protocol):
    """前端 → 服务端。event['type'] 决定分支。"""
    type: str


def event_start() -> dict:
    return {"type": "start"}


def event_submit(answer: str, think_s: float = 0.0) -> dict:
    return {"type": "submit", "answer": answer, "think_s": think_s}


def event_skip_example() -> dict:
    """学生主动要答案：跳过这次思考，直接看解答。"""
    return {"type": "skip_example"}


# ---------------------------------------------------------------- 状态机

FIELDS = ("phase", "kp_id", "seq", "example_idx", "question_idx",
          "current_q_id", "attempts", "replans")


@dataclass
class Ctx:
    store: Store
    teacher: Teacher
    grader: Grader
    trace: Trace
    student_id: str
    course_id: str = COURSE


def _sess_state(row) -> dict:
    return {k: row[k] for k in FIELDS}


def _enter_next_node(ctx: Ctx, st: dict, after_seq: int = 0) -> tuple[dict, dict]:
    """移动到下一个节点，返回 (新状态, action)。"""
    nxt = ctx.store.next_pending(ctx.student_id, ctx.course_id, after_seq)
    if nxt is None:
        st.update(phase="done", kp_id=None, seq=None, current_q_id=None)
        return st, {"type": "done", "summary": _summary(ctx)}

    ctx.store.mark(ctx.student_id, ctx.course_id, nxt["seq"], "current")
    kp = ctx.store.kp(nxt["kp_id"])
    st.update(phase="explain", kp_id=nxt["kp_id"], seq=nxt["seq"],
              example_idx=0, question_idx=0, current_q_id=None, attempts=0, replans=0)
    ctx.trace.log("node_enter", seq=nxt["seq"], anchor=kp["anchor"],
                  title=kp["title"], threshold=nxt["threshold"])
    return st, {"type": "node_enter", "kp": kp["anchor"], "title": kp["title"],
                "seq": nxt["seq"], "threshold": nxt["threshold"],
                "has_questions": bool(kp["has_questions"])}


def _summary(ctx: Ctx) -> dict:
    r = ctx.store.con.execute(
        "SELECT status, COUNT(*) n FROM outline WHERE student_id=? AND course_id=? "
        "GROUP BY status", (ctx.student_id, ctx.course_id)).fetchall()
    by = {row["status"]: row["n"] for row in r}
    m = ctx.store.con.execute(
        "SELECT AVG(level) avg, COUNT(*) n FROM mastery WHERE student_id=?",
        (ctx.student_id,)).fetchone()
    a = ctx.store.con.execute(
        "SELECT COUNT(*) n, COALESCE(SUM(correct),0) c FROM answer "
        "WHERE student_id=? AND source='question'", (ctx.student_id,)).fetchone()
    return {"nodes": by,
            "mastery_avg": round(m["avg"] or 0.0, 3), "mastery_nodes": m["n"] or 0,
            "questions": a["n"] or 0, "correct": a["c"] or 0}


def step(ctx: Ctx, sid: str, ev: dict) -> dict:
    """推进一格。返回给前端渲染的 action。"""
    row = ctx.store.session(sid)
    st = _sess_state(row)
    ev_type = str(ev.get("type") or "")
    phase = str(st["phase"] or "")
    ctx.trace.log("event", type=ev_type, phase=phase, kp=st.get("kp_id"))

    handlers: dict[tuple[str, str], object] = {
        ("start", "start"): _on_start,
        ("explain", "start"): _on_explain,
        ("explain_done", "start"): _on_begin_practice,
        ("explain_done", "submit"): _on_begin_practice,
        ("example", "submit"): _on_example_answer,
        ("example", "skip_example"): _on_example_skip,
        ("example_done", "start"): _on_next_example,
        ("example_done", "submit"): _on_next_example,
        ("question", "submit"): _on_question_answer,
    }
    handler = handlers.get((phase, ev_type))

    if handler is None:
        action = {"type": "error",
                  "message": f"illegal event {ev_type} in phase {phase}"}
        ctx.store.save_session(sid, **st)
        return action

    st, action = handler(ctx, st, ev)  # type: ignore[operator]
    ctx.store.save_session(sid, **st)
    ctx.store.commit()
    return action


# ---- 各相位处理 -------------------------------------------------

def _on_start(ctx: Ctx, st: dict, ev: dict) -> tuple[dict, dict]:
    return _enter_next_node(ctx, st)


def _on_explain(ctx: Ctx, st: dict, ev: dict) -> tuple[dict, dict]:
    """讲解。讲完进入 explain_done，等学生点“开始做题”。"""
    kp = ctx.store.kp(st["kp_id"])
    mat = ctx.store.material(st["kp_id"])
    text = ctx.teacher.explain(kp["title"], mat)
    ctx.trace.log("explain", anchor=kp["anchor"], chars=len(text),
                  blocks=len(mat["lesson_blocks"]))
    st.update(phase="explain_done")
    return st, {"type": "explain", "kp": kp["anchor"], "title": kp["title"],
                "text": text, "formulas": len(mat["equations"]),
                "next_examples": len(mat["examples"]),
                "next_questions": len(mat["questions"])}


def _on_begin_practice(ctx: Ctx, st: dict, ev: dict) -> tuple[dict, dict]:
    """学生看完讲解：有例题先上例题，否则直接练习题。"""
    kp = ctx.store.kp(st["kp_id"])
    mat = ctx.store.material(st["kp_id"])
    if mat["examples"]:
        st.update(phase="example", example_idx=0)
        ex = mat["examples"][0]
        ctx.trace.log("example_ask", anchor=kp["anchor"], example_id=ex["id"])
        return st, {"type": "ask_example", "example_id": ex["id"],
                    "kp": kp["anchor"], "question": ex["question"], "index": 0,
                    "total": len(mat["examples"]), "hints": []}
    return _to_questions(ctx, st, mat, kp)


def _on_example_answer(ctx: Ctx, st: dict, ev: dict) -> tuple[dict, dict]:
    kp = ctx.store.kp(st["kp_id"])
    mat = ctx.store.material(st["kp_id"])
    ex = mat["examples"][st["example_idx"] or 0]

    submitted = ev.get("answer", "")
    think_s = _num(ev.get("think_s"))
    # 例题不判对错、不计入 mastery（dd 2026-12-01）。只记录学生真的想过了。
    ctx.store.record_answer(ctx.student_id, ex["id"], submitted, False,
                            source="example", time_s=think_s)
    ctx.trace.log("example_answer", anchor=kp["anchor"], example_id=ex["id"],
                  submitted=submitted, think_s=think_s)
    return _emit_solution(st, mat, ex, skipped=False)


def _on_example_skip(ctx: Ctx, st: dict, ev: dict) -> tuple[dict, dict]:
    kp = ctx.store.kp(st["kp_id"])
    mat = ctx.store.material(st["kp_id"])
    ex = mat["examples"][st["example_idx"] or 0]
    ctx.trace.log("example_skip", anchor=kp["anchor"], example_id=ex["id"])
    return _emit_solution(st, mat, ex, skipped=True)


def _emit_solution(st: dict, mat: dict, ex: dict, skipped: bool) -> tuple[dict, dict]:
    """学生作答（或主动要答案）后，才放出解答。"""
    idx = st["example_idx"] or 0
    st.update(phase="example_done", example_idx=idx + 1)
    return st, {"type": "solution", "example_id": ex["id"],
                "solution": ex["answer"], "steps": ex["steps"],
                "skipped": skipped,
                "has_more": (idx + 1) < len(mat["examples"]),
                "remaining": len(mat["examples"]) - idx - 1}


def _on_next_example(ctx: Ctx, st: dict, ev: dict) -> tuple[dict, dict]:
    kp = ctx.store.kp(st["kp_id"])
    mat = ctx.store.material(st["kp_id"])
    idx = st["example_idx"] or 0
    if idx < len(mat["examples"]):
        ex = mat["examples"][idx]
        st.update(phase="example")
        return st, {"type": "ask_example", "example_id": ex["id"],
                    "kp": kp["anchor"], "question": ex["question"], "index": idx,
                    "total": len(mat["examples"]), "hints": []}
    return _to_questions(ctx, st, mat, kp)


def _to_questions(ctx: Ctx, st: dict, mat: dict, kp, solution: dict | None = None) -> tuple[dict, dict]:
    if not mat["questions"]:
        # 无题节点：讲完即过
        ctx.store.mark(ctx.student_id, ctx.course_id, st["seq"], "done")
        ctx.trace.log("node_done", anchor=kp["anchor"], reason="no_questions")
        st, act = _enter_next_node(ctx, st, after_seq=st["seq"] or 0)
        act = {"type": "node_passed", "kp": kp["anchor"], "reason": "no_questions",
               "next": act}
        return st, act

    q = mat["questions"][0]
    st.update(phase="question", question_idx=0, current_q_id=q["q_id"])
    return st, {"type": "ask_question", "q_id": q["q_id"], "kp": kp["anchor"],
                "question": q["question"],
                "kind": q["kind"], "index": 0, "total": len(mat["questions"])}


def _num(v) -> float:
    try:
        return float(v or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _on_question_answer(ctx: Ctx, st: dict, ev: dict) -> tuple[dict, dict]:
    kp = ctx.store.kp(st["kp_id"])
    mat = ctx.store.material(st["kp_id"])
    q = next((x for x in mat["questions"] if x["q_id"] == st["current_q_id"]), None)
    if q is None:
        st, act = _enter_next_node(ctx, st, after_seq=st["seq"] or 0)
        return st, {"type": "error", "message": "current question vanished",
                    "next": act}

    submitted = ev.get("answer", "")
    think_s = _num(ev.get("think_s"))
    res = ctx.grader(q, submitted)
    verdict = res.get("verdict", "needs_llm")
    ctx.trace.log("question_answer", anchor=kp["anchor"], q_id=q["q_id"],
                  submitted=submitted, verdict=verdict,
                  detail=res.get("detail", ""), think_s=think_s)

    if verdict == "needs_llm":
        # M1：不接 judge。本题不计分，但必须推进，避免卡在同一题。
        st.update(attempts=(st["attempts"] or 0) + 1)
        note = {"q_id": q["q_id"], "question": q["question"],
                "answer": q["answer"], "submitted": submitted,
                "note": "M1 未接 LLM judge，此题不计入掌握度"}
        idx = (st["question_idx"] or 0) + 1
        if idx < len(mat["questions"]):
            q2 = mat["questions"][idx]
            st.update(question_idx=idx, current_q_id=q2["q_id"])
            return st, {"type": "needs_judge", **note,
                        "next": {"type": "ask_question", "q_id": q2["q_id"],
                                 "kp": kp["anchor"],
                                 "question": q2["question"], "kind": q2["kind"],
                                 "index": idx, "total": len(mat["questions"])}}
        # 题用完了仍未达标：按未达标收尾（重讲或前进）
        st2, base = _resolve_unmet_node(ctx, st, kp, {})
        base.update(note)
        base["type"] = "needs_judge"
        return st2, base

    correct = (verdict == "correct")
    ctx.store.record_answer(ctx.student_id, q["q_id"], submitted, correct,
                            source="question", time_s=think_s)
    level = ctx.store.refresh_mastery(ctx.student_id, st["kp_id"])
    threshold = ctx.store.node_at(ctx.student_id, ctx.course_id, st["seq"])["threshold"]
    st.update(attempts=(st["attempts"] or 0) + 1)
    ctx.trace.log("mastery", anchor=kp["anchor"], level=round(level, 4),
                  threshold=threshold, attempts=st["attempts"])

    fb = ctx.teacher.feedback(q, submitted, correct)
    base = {"type": "feedback", "correct": correct, "detail": res.get("detail", ""),
            "feedback": fb, "level": round(level, 4), "threshold": threshold}

    if level >= threshold:
        ctx.store.mark(ctx.student_id, ctx.course_id, st["seq"], "done")
        ctx.trace.log("node_done", anchor=kp["anchor"], level=round(level, 4))
        st2, nxt = _enter_next_node(ctx, st, after_seq=st["seq"] or 0)
        base["outcome"] = "node_passed"
        base["next"] = nxt
        return st2, base

    if st["attempts"] >= MAX_ATTEMPTS_PER_KP:
        return _resolve_unmet_node(ctx, st, kp, base, level)

    # 同节点下一道题
    idx = (st["question_idx"] or 0) + 1
    if idx < len(mat["questions"]):
        q2 = mat["questions"][idx]
        st.update(question_idx=idx, current_q_id=q2["q_id"])
        base["outcome"] = "next_question"
        base["next"] = {"type": "ask_question", "q_id": q2["q_id"],
                        "kp": kp["anchor"],
                        "question": q2["question"], "kind": q2["kind"],
                        "index": idx, "total": len(mat["questions"])}
        return st, base

    # 题做完了仍未达标：重讲，或记录未掌握后前进（不再原地重复判同一题）
    return _resolve_unmet_node(ctx, st, kp, base, level)


def _resolve_unmet_node(ctx: Ctx, st: dict, kp, base: dict,
                        level: float | None = None) -> tuple[dict, dict]:
    """节点题做完/用完仍未达标时的收尾：能重讲就重讲，否则记未掌握并前进。"""
    lv = round(level, 4) if level is not None else None
    if (st["replans"] or 0) < MAX_REPLANS:
        st["replans"] = (st["replans"] or 0) + 1
        st.update(attempts=0, phase="explain", current_q_id=None)
        ctx.trace.log("replan", anchor=kp["anchor"], level=lv)
        base["outcome"] = "replan"
        base["next"] = {"type": "re_explain", "kp": kp["anchor"],
                        "title": kp["title"], "reason": "below_threshold"}
        return st, base
    # 重讲上限到了：记录未掌握，前进
    ctx.store.mark(ctx.student_id, ctx.course_id, st["seq"], "done")
    ctx.trace.log("node_abandoned", anchor=kp["anchor"], level=lv)
    st2, nxt = _enter_next_node(ctx, st, after_seq=st["seq"] or 0)
    base["outcome"] = "node_abandoned"
    base["next"] = nxt
    return st2, base


# ---------------------------------------------------------------- 批量驱动（eval 用）

@dataclass
class Stats:
    steps: int = 0
    nodes_done: int = 0
    nodes_abandoned: int = 0
    questions: int = 0
    correct: int = 0
    examples: int = 0
    replans: int = 0
    stopped_reason: str = ""


def run(ctx: Ctx, sid: str, student, verbose: bool = True) -> Stats:
    """循环调 step 直到 done。student 需实现 answer(action) -> (提交, 思考秒数)。"""
    say = (lambda *a: print(*a)) if verbose else (lambda *a: None)
    st = Stats()
    ev = event_start()

    while st.steps < MAX_STEPS:
        action = step(ctx, sid, ev)
        st.steps += 1
        t = action["type"]

        if t == "done":
            st.stopped_reason = "outline_exhausted"
            break

        if t in ("node_passed", "node_abandoned") and \
                (action.get("next") or {}).get("type") == "done":
            st.nodes_done += int(t == "node_passed")
            st.nodes_abandoned += int(t == "node_abandoned")
            st.stopped_reason = "outline_exhausted"
            break

        if t == "explain":
            say(f"\n[{action['kp']}] {action['title']}")
            say("   " + action["text"][:160].replace("\n", " "))
            ev = {"type": "start"}

        elif t == "ask_example":
            ans, secs = student.answer(action)
            say(f"   例题 {action['index']+1}/{action['total']}: "
                f"{action['question'][:80]}")
            say(f"        学生想 {secs:.0f}s → {ans!r}")
            st.examples += 1
            ev = event_submit(ans, secs)

        elif t == "solution_and_ask_example":
            say(f"        解答: {action['solution'][:100]}")
            ans, secs = student.answer(
                {"question": action["next_example"], "q_id": action["example_id"]})
            say(f"        下一例题 → {ans!r}")
            st.examples += 1
            ev = event_submit(ans, secs)

        elif t == "ask_question":
            ans, secs = student.answer(action)
            st.questions += 1
            ev = event_submit(ans, secs)

        elif t == "feedback":
            st.correct += int(action["correct"])
            say(f"   {'✓' if action['correct'] else '✗'} level={action['level']:.2f} "
                f"{action['detail'][:50]}")
            oc = action.get("outcome")
            if oc == "node_passed":
                st.nodes_done += 1
                say("   → 通过")
                if (action.get("next") or {}).get("type") == "done":
                    st.stopped_reason = "outline_exhausted"
                    break
                ev = {"type": "start", "carry": action.get("next")}
            elif oc == "node_abandoned":
                st.nodes_abandoned += 1
                say("   → 未通过，前进")
                if (action.get("next") or {}).get("type") == "done":
                    st.stopped_reason = "outline_exhausted"
                    break
                ev = {"type": "start", "carry": action.get("next")}
            elif oc == "replan":
                st.replans += 1
                say("   → 重讲")
                ev = {"type": "start"}
            elif oc == "next_question":
                ev = event_submit(answer_again(student, action["next"]))
            else:
                ev = event_submit(answer_again(student, action.get("next") or {}))

        elif t == "needs_judge":
            say(f"   ? 需 LLM 判分，跳过：{action['question'][:50]}")
            nx = action.get("next") or {}
            if nx.get("type") == "done":
                st.stopped_reason = "outline_exhausted"
                break
            if action.get("outcome") == "node_abandoned":
                st.nodes_abandoned += 1
            elif action.get("outcome") == "replan":
                st.replans += 1
            if nx.get("type") == "ask_question":
                ev = event_submit(answer_again(student, nx))
            else:
                ev = {"type": "start"}

        elif t == "node_passed":
            st.nodes_done += 1
            ev = {"type": "start"}

        elif t == "error":
            say(f"   ! {action.get('message')}")
            st.stopped_reason = "error"
            break

        else:
            ev = {"type": "start"}

    if not st.stopped_reason:
        st.stopped_reason = "max_steps"
    ctx.trace.log("run_end", **asdict(st))
    return st


def answer_again(student, action: dict) -> str:
    ans, _ = student.answer(action)
    return ans
