#!/usr/bin/env python3
"""T8 可靠性演练：mid-lesson kill→resume（课中杀进程→恢复）、LLM timeout→fallback（超时→降级）、cost cap（人民币成本上限）。

用法：
    .venv/bin/python scripts/reliability_drills.py
    .venv/bin/python scripts/reliability_drills.py --only kill|timeout|cost_cap
    .venv/bin/python scripts/reliability_drills.py --json-out /tmp/reliability.json

约束：
- 所有 DB（数据库）/trace（链路追踪）文件都放在临时目录，结束即清理；不改 data/ 与仓库根 trace.jsonl。
- 不访问网络、不读取/打印 .env 里的密钥；kill 演练的子进程强制 `--components dev`。
- 测试可直接 import 本模块调用 `drill_kill_resume` / `drill_timeout_fallback` / `drill_cost_cap`。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx
from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite import SqliteSaver

from api.app import create_app
from app.seed import seed_ch23
from domain.enums import Verdict
from llm import (
    LLMError,
    LLMGateway,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    build_llm_components,
)
from runtime.teaching.hints import fallback_hint, generate_hint


def _require(condition: Any, message: str) -> None:
    """显式断言；失败抛出 AssertionError 并带上下文。"""
    if not condition:
        raise AssertionError(message)


def _now_ms() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------------------
# SSE（Server-Sent Events，服务器推送事件）解析 / 客户端辅助
# ---------------------------------------------------------------------------

def _parse_sse_text(text: str) -> list[dict[str, Any]]:
    """从完整 SSE 响应文本解析 data JSON 事件（TestClient 用）。"""
    events: list[dict[str, Any]] = []
    for raw_block in text.replace("\r\n", "\n").split("\n\n"):
        if not raw_block.strip():
            continue
        data_lines: list[str] = []
        for line in raw_block.split("\n"):
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if not data_lines:
            continue
        try:
            event = json.loads("\n".join(data_lines))
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _consume_turn(
    client: httpx.Client,
    lesson_id: str,
    action: dict[str, Any],
    *,
    timeout: float = 20.0,
) -> list[dict[str, Any]]:
    """发送 turn 请求并消费 SSE（Server-Sent Events，服务器推送事件）直到 turn_completed。"""
    with client.stream(
        "POST",
        f"/api/lessons/{lesson_id}/turn",
        json={"action": action},
        timeout=timeout,
    ) as response:
        if response.status_code != 200:
            body = response.read().decode("utf-8", "replace")
            raise AssertionError(
                f"turn 请求失败 HTTP {response.status_code}: {body[:400]}"
            )
        events: list[dict[str, Any]] = []
        data_lines: list[str] = []
        completed = False
        for raw_line in response.iter_lines():
            line = raw_line.rstrip("\r")
            if not line:
                if data_lines:
                    raw = "\n".join(data_lines)
                    data_lines = []
                    try:
                        event = json.loads(raw)
                    except json.JSONDecodeError:
                        event = None
                    if isinstance(event, dict):
                        events.append(event)
                        if event.get("type") == "turn_completed":
                            completed = True
                            break
                continue
            if line.startswith(":"):
                continue
            if line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if not completed and data_lines:
            try:
                event = json.loads("\n".join(data_lines))
            except json.JSONDecodeError:
                event = None
            if isinstance(event, dict):
                events.append(event)
                completed = event.get("type") == "turn_completed"
        _require(
            completed,
            f"SSE 未收到 turn_completed，事件类型：{[e.get('type') for e in events]}",
        )
        return events


def _turn_via_testclient(
    client: Any,
    lesson_id: str,
    action: dict[str, Any],
) -> list[dict[str, Any]]:
    """TestClient 同步发送 turn，解析完整 SSE 响应。"""
    response = client.post(
        f"/api/lessons/{lesson_id}/turn",
        json={"action": action},
    )
    if response.status_code != 200:
        raise AssertionError(
            f"turn 请求失败 HTTP {response.status_code}: {response.text[:400]}"
        )
    _require(
        "text/event-stream" in response.headers.get("content-type", ""),
        f"turn 响应不是 SSE：{response.headers.get('content-type')!r}",
    )
    events = _parse_sse_text(response.text)
    _require(
        bool(events) and events[-1].get("type") == "turn_completed",
        f"SSE 未收到 turn_completed，事件类型：{[e.get('type') for e in events]}",
    )
    return events


# ---------------------------------------------------------------------------
# 临时数据库 / 检查点辅助
# ---------------------------------------------------------------------------

def _seed_db_with_credits(db: Path, credits: int = 10) -> None:
    # Legacy planner fallback drill: seed without a structured plan snapshot.
    seed_ch23(db, register_plan=False)
    conn = sqlite3.connect(str(db))
    try:
        conn.execute(
            "INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) "
            "VALUES (1,2,?,1,?)",
            (int(credits), _now_ms()),
        )
        conn.commit()
    finally:
        conn.close()


def _latest_session_id(db: Path) -> int:
    conn = sqlite3.connect(str(db))
    try:
        row = conn.execute(
            "SELECT id FROM lesson_session ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    _require(row is not None, "未找到 lesson_session")
    return int(row[0])


def _checkpoint_values(db: Path, thread_id: str) -> dict[str, Any]:
    """读取 per-lesson thread（每课线程）的 LangGraph 检查点状态。"""
    conn = sqlite3.connect(str(db), check_same_thread=False)
    try:
        saver = SqliteSaver(conn)
        tup = saver.get_tuple({"configurable": {"thread_id": thread_id}})
        if tup is None:
            return {}
        checkpoint = tup.checkpoint or {}
        values = (
            checkpoint.get("channel_values", {})
            if isinstance(checkpoint, dict)
            else {}
        )
        return dict(values) if isinstance(values, dict) else {}
    finally:
        conn.close()


def _fetch_short_text_practice_item(
    db: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """从 seed（种子）数据库取一条真实 short_text（短文本）练习题及其 KP（知识点）。"""
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT iv.id AS item_version_id, iv.item_id, iv.stem, iv.answer_type, "
            "       iv.answer, iv.answer_spec, iv.solution_steps, "
            "       i.knowledge_point_id, i.purpose "
            "FROM item_version iv JOIN item i ON i.id = iv.item_id "
            "WHERE i.purpose = 1 AND i.status = 0 AND iv.status = 4 "
            "  AND iv.answer_type = 3 "
            "ORDER BY iv.id LIMIT 1"
        ).fetchone()
        _require(row is not None, "seed 数据中没有 short_text 练习题")
        item = dict(row)
        kp_row = conn.execute(
            "SELECT id, title FROM knowledge_point WHERE id = ?",
            (int(item["knowledge_point_id"]),),
        ).fetchone()
        kp = {
            "id": int(item["knowledge_point_id"]),
            "title": str(kp_row["title"]) if kp_row is not None else "",
        }
        return item, kp
    finally:
        conn.close()


def _hint_material(kp: dict[str, Any]) -> dict[str, Any]:
    return {
        "subject": {"code": "physics"},
        "kp": kp,
        "blocks": [],
        "equations": [],
        "visuals": [],
        "weak_kps": [],
    }


# ---------------------------------------------------------------------------
# Drill 1：mid-lesson kill → resume（真实子进程）
# ---------------------------------------------------------------------------

def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _stop_process(proc: subprocess.Popen[Any] | None) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.wait(timeout=5)
            except Exception:
                pass


def _wait_server_ready(
    proc: subprocess.Popen[Any],
    base_url: str,
    *,
    timeout_s: float = 20.0,
) -> None:
    deadline = time.monotonic() + timeout_s
    last_error = "unknown"
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server 提前退出，returncode={proc.returncode}")
        try:
            response = httpx.get(f"{base_url}/api/me", timeout=0.5)
            if response.status_code in (200, 401):
                return
            last_error = f"HTTP {response.status_code}"
        except Exception as exc:  # noqa: BLE001 - 启动阶段连接失败属正常
            last_error = type(exc).__name__
        time.sleep(0.05)
    raise RuntimeError(f"server {timeout_s}s 内未就绪：{last_error}")


def _launch_dev_server(
    tmp_path: Path,
    db_path: Path,
    trace_path: Path,
    label: str,
) -> tuple[subprocess.Popen[Any], str, int]:
    """启动临时 dev API 子进程（最多重试 3 次端口冲突）。"""
    last_error = ""
    for attempt in range(3):
        port = _free_port()
        base_url = f"http://127.0.0.1:{port}"
        log_path = tmp_path / f"server_{label}_{attempt}.log"
        cmd = [
            sys.executable,
            "-m",
            "api.server",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--db",
            str(db_path),
            "--dev-credits",
            "10",
            "--components",
            "dev",
            "--trace-path",
            str(trace_path),
        ]
        with open(log_path, "wb") as log_handle:
            proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT),
                env=os.environ.copy(),
                stdout=log_handle,
                stderr=subprocess.STDOUT,
            )
        try:
            _wait_server_ready(proc, base_url)
            return proc, base_url, port
        except Exception as exc:  # noqa: BLE001
            _stop_process(proc)
            try:
                log_tail = log_path.read_text(encoding="utf-8", errors="replace")[-800:]
            except OSError:
                log_tail = ""
            last_error = f"{exc}; log_tail={log_tail!r}"
            if "address already in use" in log_tail.lower():
                continue
            break
    raise RuntimeError(f"dev server 启动失败：{last_error}")


def _continuation_action_type(prompt: dict[str, Any]) -> str | None:
    """按当前 prompt（提示）选择合法的继续动作。"""
    actions = prompt.get("actions")
    ids = [
        str(action.get("id"))
        for action in (actions if isinstance(actions, list) else [])
        if isinstance(action, dict) and action.get("id") is not None
    ]
    if "continue" in ids or prompt.get("kind") == "continue":
        return "continue"
    if prompt.get("kind") == "question" and prompt.get("stage") == "example":
        return "skip"
    if (
        prompt.get("kind") in ("question", "feedback")
        and prompt.get("stage") == "review"
    ):
        return "continue"
    return None


def drill_kill_resume() -> dict[str, Any]:
    """Drill 1：真实 API 子进程在已提交 prompt（提示）后被 SIGKILL，重启同 DB 恢复并续跑。"""
    started = time.perf_counter()
    proc1: subprocess.Popen[Any] | None = None
    proc2: subprocess.Popen[Any] | None = None
    client1: httpx.Client | None = None
    client2: httpx.Client | None = None
    with tempfile.TemporaryDirectory(prefix="ait-drill-kill-") as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "ch23.sqlite"
        trace_path = tmp_path / "trace.jsonl"
        try:
            proc1, base1, _port1 = _launch_dev_server(
                tmp_path, db_path, trace_path, "before"
            )
            client1 = httpx.Client(base_url=base1, timeout=15.0)
            login = client1.post("/api/auth/dev-login", json={})
            _require(login.status_code == 200, f"dev-login 失败：{login.status_code} {login.text}")
            me = client1.get("/api/me")
            _require(me.status_code == 200, f"/api/me 失败：{me.status_code}")

            opened_resp = client1.post("/api/lessons", json={"chapter_id": "ch23"})
            _require(
                opened_resp.status_code == 200,
                f"开课失败：{opened_resp.status_code} {opened_resp.text[:300]}",
            )
            opened = opened_resp.json()
            lesson_id = str(opened["lesson_id"])
            initial_version = int(opened["snapshot"]["version"])
            _require(
                initial_version == 1,
                f"新开课版本应为 1，实际 {initial_version}",
            )

            start_action = {
                "type": "start",
                "action_id": str(uuid.uuid4()),
                "expected_version": initial_version,
            }
            events1 = _consume_turn(client1, lesson_id, start_action)
            types1 = [event.get("type") for event in events1]
            _require("turn_completed" in types1, f"首轮缺少 turn_completed：{types1}")
            _require("error" not in types1, f"首轮出现 error 事件：{types1}")
            streamed1 = "".join(
                str(event.get("text") or "")
                for event in events1
                if event.get("type") == "stream_delta"
            )
            _require(bool(streamed1.strip()), "首轮未收到讲解流式文本")

            state_resp = client1.get(f"/api/lessons/{lesson_id}/state")
            _require(state_resp.status_code == 200, "首轮后读取 state 失败")
            state_before = state_resp.json()
            prompt_before = state_before.get("prompt")
            timeline_before = state_before.get("timeline") or []
            _require(isinstance(prompt_before, dict), "首轮后没有 prompt")
            _require(
                bool(timeline_before),
                "首轮后 timeline 为空，无法验证恢复",
            )
            _require(
                str(timeline_before[-1].get("text") or "").strip() != "",
                "timeline 最后一条没有文本",
            )
            prompt_id_before = prompt_before.get("prompt_id")
            question_id_before = prompt_before.get("question_id")
            preserved_version = int(state_before["version"])
            last_timeline_text = str(timeline_before[-1].get("text") or "")

            # 突然杀进程（POSIX 上 proc.kill() 即 SIGKILL）。
            proc1.kill()
            kill_returncode = proc1.wait(timeout=10)
            _require(proc1.poll() is not None, "server 进程在 kill() 后仍存活")
            proc1 = None
            killed_at = time.perf_counter()

            # 同 DB 换端口重启；继续用旧 cookie（默认 secret 稳定，cookie 按 host 不按端口）。
            restart_started = time.perf_counter()
            proc2, base2, _port2 = _launch_dev_server(
                tmp_path, db_path, trace_path, "after"
            )
            restart_ms = (time.perf_counter() - restart_started) * 1000
            client2 = httpx.Client(
                base_url=base2,
                cookies=client1.cookies,
                timeout=15.0,
            )
            state_started = time.perf_counter()
            resumed_resp = client2.get(f"/api/lessons/{lesson_id}/state")
            state_resume_ms = (time.perf_counter() - state_started) * 1000
            _require(
                resumed_resp.status_code == 200,
                f"旧 cookie 重启后访问 state 失败：{resumed_resp.status_code}",
            )
            state_after = resumed_resp.json()
            _require(
                state_after.get("lesson_id") == lesson_id,
                "重启后 lesson_id 不一致",
            )
            _require(
                int(state_after.get("version")) == preserved_version,
                f"重启后 version 不一致：{state_after.get('version')} != {preserved_version}",
            )
            _require(
                state_after.get("prompt") == prompt_before,
                "重启后 prompt 未完整保留",
            )
            _require(
                state_after.get("timeline") == timeline_before,
                "重启后 timeline 未完整保留",
            )
            _require(
                state_after.get("in_progress_turn_id") is None,
                "重启后仍显示 in_progress_turn_id",
            )
            _require(
                state_after.get("status") == "active",
                f"重启后课次状态异常：{state_after.get('status')}",
            )

            continuation_type = _continuation_action_type(state_after["prompt"])
            _require(
                continuation_type is not None,
                f"无法为 prompt 选择继续动作：{state_after['prompt'].get('kind')}",
            )
            continuation_action = {
                "type": continuation_type,
                "action_id": str(uuid.uuid4()),
                "expected_version": int(state_after["version"]),
            }
            continuation_started = time.perf_counter()
            events2 = _consume_turn(client2, lesson_id, continuation_action)
            continuation_ms = (time.perf_counter() - continuation_started) * 1000
            types2 = [event.get("type") for event in events2]
            _require(
                "turn_completed" in types2,
                f"续跑缺少 turn_completed：{types2}",
            )
            _require("error" not in types2, f"续跑出现 error 事件：{types2}")
            snapshot_after = events2[-1]["snapshot"]
            _require(
                snapshot_after.get("lesson_id") == lesson_id,
                "续跑后 lesson_id 不一致",
            )
            _require(
                int(snapshot_after["version"]) == preserved_version + 1,
                f"续跑后 version 未递增：{snapshot_after['version']}",
            )
            prompt_after = snapshot_after.get("prompt") or {}
            _require(
                prompt_after.get("prompt_id") != prompt_id_before,
                "续跑后 prompt 未更新",
            )
            timeline_after = snapshot_after.get("timeline") or []
            _require(
                len(timeline_after) > len(timeline_before),
                f"续跑后 timeline 未增长：{len(timeline_before)} -> {len(timeline_after)}",
            )
            total_recovery_ms = (time.perf_counter() - killed_at) * 1000
            wall_ms = (time.perf_counter() - started) * 1000

            metrics = {
                "lesson_id": lesson_id,
                "preserved_version": preserved_version,
                "preserved_prompt_kind": prompt_before.get("kind"),
                "preserved_prompt_id": prompt_id_before,
                "preserved_question_id": question_id_before,
                "preserved_timeline_entries": len(timeline_before),
                "last_timeline_text": last_timeline_text,
                "streamed_text": streamed1,
                "kill_returncode": kill_returncode,
                "process_gone": True,
                "cookie_reused_without_relogin": True,
                "restart_ms": round(restart_ms, 2),
                "state_resume_ms": round(state_resume_ms, 2),
                "continuation_action": continuation_type,
                "continuation_ms": round(continuation_ms, 2),
                "total_recovery_ms": round(total_recovery_ms, 2),
                "continued_version": int(snapshot_after["version"]),
                "continued_prompt_kind": prompt_after.get("kind"),
                "continued_timeline_entries": len(timeline_after),
                "continuation_events": types2,
                "wall_ms": round(wall_ms, 2),
            }
            number = (
                f"resume 成功 1/1，保留 version={preserved_version}、"
                f"timeline={len(timeline_before)} 条，恢复续跑 {total_recovery_ms:.0f} ms，"
                f"续跑 OK（v{preserved_version}→v{snapshot_after['version']}，"
                f"timeline→{len(timeline_after)} 条）"
            )
            return {
                "name": "kill",
                "passed": True,
                "number": number,
                "metrics": metrics,
                "wall_ms": round(wall_ms, 2),
            }
        finally:
            for client in (client1, client2):
                if client is not None:
                    try:
                        client.close()
                    except Exception:
                        pass
            _stop_process(proc1)
            _stop_process(proc2)


# ---------------------------------------------------------------------------
# Drill 2：LLM timeout → fallback（超时→降级）
# ---------------------------------------------------------------------------

class _TimeoutProvider:
    """Fake（假）provider：每次调用都抛可重试 timeout（超时）。"""

    provider_name = "fake-timeout"
    model = "fake-model"

    def __init__(self) -> None:
        self.complete_calls = 0
        self.stream_calls = 0
        self.last_stream_finish_reason: str | None = None
        self.last_stream_usage: LLMUsage | None = None

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.complete_calls += 1
        raise LLMError("timeout", retryable=True, provider=self.provider_name)

    def stream(self, request: LLMRequest) -> Iterator[str]:
        self.stream_calls += 1
        raise LLMError("timeout", retryable=True, provider=self.provider_name)


def drill_timeout_fallback() -> dict[str, Any]:
    """Drill 2：planner（规划器）+ explain（讲解）+ grader（判分器）+ hint（提示）全部超时降级。"""
    started = time.perf_counter()
    traces: list[dict[str, Any]] = []
    provider = _TimeoutProvider()
    with patch.dict(os.environ, {"LLM_MAX_COST_RMB": ""}, clear=False):
        components = build_llm_components(
            provider=provider,
            max_retries=1,
            retry_delay_s=0,
            trace_sink=traces.append,
        )
    _require(
        components.gateway.max_cost_rmb is None,
        "timeout drill 不应受 LLM_MAX_COST_RMB 影响",
    )
    checks: dict[str, bool] = {}

    with tempfile.TemporaryDirectory(prefix="ait-drill-timeout-") as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "ch23.sqlite"
        trace_path = tmp_path / "trace.jsonl"
        _seed_db_with_credits(db_path)
        item, kp = _fetch_short_text_practice_item(db_path)
        app = create_app(
            str(db_path),
            teacher=components.teacher,
            grader=components.grader,
            planner=components.planner,
            trace_path=str(trace_path),
            ping_interval_s=0.2,
            legacy_planner_fallback=True,
        )
        client = TestClient(app)
        try:
            login = client.post("/api/auth/dev-login", json={})
            _require(login.status_code == 200, "timeout drill dev-login 失败")
            opened_resp = client.post("/api/lessons", json={"chapter_id": "ch23"})
            _require(opened_resp.status_code == 200, "timeout drill 开课失败")
            opened = opened_resp.json()
            lesson_id = str(opened["lesson_id"])
            initial_version = int(opened["snapshot"]["version"])
            action = {
                "type": "start",
                "action_id": str(uuid.uuid4()),
                "expected_version": initial_version,
            }
            events = _turn_via_testclient(client, lesson_id, action)
            turn_types = [event.get("type") for event in events]
            _require("error" not in turn_types, f"timeout drill 出现 error 事件：{turn_types}")

            snapshot = events[-1]["snapshot"]
            _require(
                int(snapshot["version"]) == initial_version + 1,
                "timeout drill version 未递增",
            )
            prompt = snapshot.get("prompt") or {}
            _require(prompt.get("kind") == "continue", f"timeout drill prompt 异常：{prompt}")
            streamed = "".join(
                str(event.get("text") or "")
                for event in events
                if event.get("type") == "stream_delta"
            )
            timeline = snapshot.get("timeline") or []
            _require(
                bool(timeline) and timeline[-1].get("kind") == "explain",
                f"timeout drill timeline 异常：{timeline}",
            )
            timeline_text = str(timeline[-1].get("text") or "")
            _require(
                bool(streamed.strip()) and streamed == timeline_text,
                "timeout drill 流式文本与 timeline 不一致",
            )
            _require(
                timeline[-1].get("incomplete") and "教材原文" in streamed,
                f"timeout drill 未保留教材原文：{streamed!r}",
            )
            checks["explain"] = True

            # 从 checkpoint（检查点）确认 planner 使用了确定性 fallback segments（分段）。
            session_id = _latest_session_id(db_path)
            values = _checkpoint_values(db_path, f"2:1:{session_id}")
            segments = values.get("explain_segments") or []
            context_pack = values.get("context_pack") or {}
            allowed_block_ids = {
                int(block["id"])
                for block in (context_pack.get("blocks") or [])
                if isinstance(block, dict) and block.get("id") is not None
            }
            covered: set[int] = set()
            fallback_segment_ok = bool(segments)
            for segment in segments:
                if not isinstance(segment, dict):
                    fallback_segment_ok = False
                    continue
                if segment.get("goal") != "讲清这一段的定义、公式和例子":
                    fallback_segment_ok = False
                covered.update(int(v) for v in (segment.get("block_ids") or []))
            if allowed_block_ids and covered != allowed_block_ids:
                fallback_segment_ok = False
            _require(
                fallback_segment_ok,
                f"planner 未使用确定性 fallback segments：{segments}",
            )
            checks["planner"] = True

            # grader：short_text（短文本）LLM judge（判分）超时 -> needs_judge（待人工判定）。
            grade_result = components.grader(
                item,
                "Resistance is the opposition to current.",
                trace_id="tr-drill-grader",
            )
            _require(
                int(grade_result.verdict) == int(Verdict.NEEDS_JUDGE),
                f"grader 未降级为 needs_judge：{grade_result}",
            )
            _require(
                "judge 失败" in str(grade_result.detail)
                and "timeout" in str(grade_result.detail),
                f"grader 降级 detail 异常：{grade_result.detail!r}",
            )
            checks["grader"] = True

            # hint（提示）：Teacher.hint 超时 -> 确定性 fallback_hint。
            material = _hint_material(kp)
            hint_text = generate_hint(
                item=item,
                kp=kp,
                material=material,
                state={},
                hint_level=1,
                teacher=components.teacher,
                trace_id="tr-drill-hint",
            )
            expected_hint = fallback_hint(item, 1, kp)
            _require(
                bool(hint_text) and hint_text == expected_hint,
                f"hint 未降级为确定性提示：{hint_text!r}",
            )
            checks["hint"] = True
            turn_events = turn_types
        finally:
            try:
                client.close()
            except Exception:
                pass
            app.state.service.close()

    llm_events = [
        event for event in traces if event.get("type") == "llm_call"
    ]
    trace_errors = [event for event in llm_events if "error" in event]
    success_events = [event for event in llm_events if "error" not in event]
    _require(
        not success_events,
        f"timeout drill 不应出现成功的 LLM 调用：{success_events}",
    )
    error_counts: dict[str, int] = {}
    for event in trace_errors:
        purpose = str(event.get("purpose"))
        error_counts[purpose] = error_counts.get(purpose, 0) + 1
    _require(
        error_counts
        == {"explain_plan": 2, "explain": 2, "judge": 2, "hint": 2},
        f"timeout drill 重试/调用次数异常：{error_counts}",
    )
    _require(
        all(bool(event.get("retryable")) for event in trace_errors),
        "timeout trace 事件应全部标记 retryable",
    )
    _require(
        all(str(event.get("error")) == "timeout" for event in trace_errors),
        "timeout trace error 字段异常",
    )
    _require(
        provider.complete_calls == 6 and provider.stream_calls == 2,
        f"provider 调用次数异常：complete={provider.complete_calls}, stream={provider.stream_calls}",
    )
    success_count = sum(1 for value in checks.values() if value)
    fallback_success = f"{success_count}/{len(checks)}"
    unhandled_errors = len([t for t in turn_events if t == "error"])
    wall_ms = (time.perf_counter() - started) * 1000
    metrics = {
        "checks": checks,
        "fallback_success": fallback_success,
        "components_degraded": [name for name, ok in checks.items() if ok],
        "unhandled_errors": unhandled_errors,
        "retries_per_call": components.gateway.max_retries,
        "attempts_per_call": components.gateway.max_retries + 1,
        "provider_calls": {
            "complete": provider.complete_calls,
            "stream": provider.stream_calls,
        },
        "trace_error_counts": error_counts,
        "trace_error_events": trace_errors,
        "planner_fallback_segments": len(segments),
        "planner_fallback_block_coverage": f"{len(covered)}/{len(allowed_block_ids)}",
        "explain_fallback_text": streamed,
        "grader_verdict": int(grade_result.verdict),
        "grader_detail": str(grade_result.detail),
        "hint_fallback_text": hint_text,
        "api_turn_events": turn_events,
        "snapshot_version": int(snapshot["version"]),
        "prompt_kind": prompt.get("kind"),
        "max_retries": components.gateway.max_retries,
        "wall_ms": round(wall_ms, 2),
    }
    number = (
        f"fallback 成功 {fallback_success}（planner+explain+grader+hint），"
        f"0 unhandled errors，retries=1（每次 2 次尝试），wall {wall_ms:.1f} ms"
    )
    return {
        "name": "timeout",
        "passed": True,
        "number": number,
        "metrics": metrics,
        "wall_ms": round(wall_ms, 2),
    }


# ---------------------------------------------------------------------------
# Drill 3：cost cap（人民币成本上限）
# ---------------------------------------------------------------------------

class _CostingProvider:
    """Fake（假）provider：每次成功调用都返回固定 RMB（人民币）成本。"""

    provider_name = "fake-cost"
    model = "fake-model"

    def __init__(self, *, cost_rmb: float = 0.004, planner_json: bool = False) -> None:
        self.cost_rmb = float(cost_rmb)
        self.planner_json = bool(planner_json)
        self.complete_calls = 0
        self.stream_calls = 0
        self.last_stream_finish_reason: str | None = None
        self.last_stream_usage: LLMUsage | None = None
        self.requests: list[LLMRequest] = []

    def _usage(self) -> LLMUsage:
        return LLMUsage(
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            cost_rmb=self.cost_rmb,
        )

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.complete_calls += 1
        self.requests.append(request)
        purpose = request.metadata.get("purpose")
        if purpose == "explain_plan" and self.planner_json:
            text = _planner_json_text(request)
        elif purpose == "judge":
            text = json.dumps(
                {"verdict": "correct", "score": 1.0, "detail": "ok"},
                ensure_ascii=False,
            )
        else:
            text = "LLM 输出。"
        return LLMResponse(
            text=text,
            model=self.model,
            usage=self._usage(),
            finish_reason="stop",
        )

    def stream(self, request: LLMRequest) -> Iterator[str]:
        self.stream_calls += 1
        self.requests.append(request)
        yield "LLM 讲解。"
        self.last_stream_finish_reason = "stop"
        self.last_stream_usage = self._usage()


def _planner_json_text(request: LLMRequest) -> str:
    """给 explain_plan（讲解规划）返回合法 JSON 分段，覆盖全部 blocks（内容块）。"""
    payload = json.loads(request.messages[1]["content"])
    block_ids = [
        int(block["id"])
        for block in (payload.get("blocks") or [])
        if isinstance(block, dict) and block.get("id") is not None
    ]
    if not block_ids:
        groups: list[list[int]] = []
    else:
        count = len(block_ids)
        group_count = min(4, count)
        size = max(1, math.ceil(count / group_count))
        groups = [block_ids[i : i + size] for i in range(0, count, size)]
    segments = [
        {
            "segment_id": f"seg:{index}",
            "title": f"LLM 段 {index + 1}",
            "goal": "llm plan",
            "block_ids": group,
        }
        for index, group in enumerate(groups)
        if group
    ]
    return json.dumps({"segments": segments}, ensure_ascii=False)


def drill_cost_cap() -> dict[str, Any]:
    """Drill 3：RMB（人民币）成本上限直接拦截、环境变量路径、以及触顶后的确定性降级。"""
    started = time.perf_counter()
    cap_rmb = 0.01
    cost_per_call = 0.004

    # --- 3a) 直接调用 gateway：0.004/次，上限 0.01 -> 放行 3 次（花 0.012），第 4 次拦截 ---
    provider = _CostingProvider(cost_rmb=cost_per_call)
    traces: list[dict[str, Any]] = []
    gateway = LLMGateway(
        provider,
        retry_delay_s=0,
        trace_sink=traces.append,
        max_cost_rmb=cap_rmb,
    )
    _require(gateway.max_cost_rmb == cap_rmb, "显式 max_cost_rmb 未生效")
    allowed_calls = 0
    blocked_at_call: int | None = None
    blocked_error = ""
    blocked_retryable: bool | None = None
    for call_no in range(1, 8):
        request = LLMRequest(
            messages=[{"role": "user", "content": f"drill call {call_no}"}],
            metadata={"purpose": "drill", "trace_id": f"tr-cap-{call_no}"},
        )
        try:
            gateway.complete(request)
        except LLMError as exc:
            blocked_at_call = call_no
            blocked_error = str(exc)
            blocked_retryable = bool(exc.retryable)
            break
        allowed_calls += 1
    _require(allowed_calls == 3, f"cap 内放行调用数异常：{allowed_calls}")
    _require(blocked_at_call == 4, f"拦截调用序号异常：{blocked_at_call}")
    _require(
        blocked_retryable is False and "cost cap exceeded" in blocked_error,
        f"拦截错误异常：retryable={blocked_retryable} error={blocked_error!r}",
    )
    _require(
        provider.complete_calls == 3,
        f"触顶后 provider 调用数仍在增长：{provider.complete_calls}",
    )
    spent_rmb = gateway.spent_cost_rmb
    remaining_rmb = gateway.remaining_cost_rmb
    _require(
        math.isclose(spent_rmb, 0.012, abs_tol=1e-9),
        f"spent_cost_rmb 异常：{spent_rmb}",
    )
    _require(
        remaining_rmb is not None and math.isclose(remaining_rmb, 0.0, abs_tol=1e-9),
        f"remaining_cost_rmb 异常：{remaining_rmb}",
    )

    # stream（流式）调用在触顶后也必须被拦截，且不触发 provider。
    stream_blocked = False
    stream_blocked_retryable: bool | None = None
    try:
        gateway.stream(
            LLMRequest(
                messages=[],
                metadata={"purpose": "explain", "trace_id": "tr-cap-stream"},
            ),
            lambda _chunk: None,
        )
    except LLMError as exc:
        stream_blocked = "cost cap exceeded" in str(exc)
        stream_blocked_retryable = bool(exc.retryable)
    _require(
        stream_blocked and stream_blocked_retryable is False,
        f"stream 触顶未拦截：blocked={stream_blocked} retryable={stream_blocked_retryable}",
    )
    _require(provider.stream_calls == 0, "stream 触顶后仍调用了 provider")

    cap_events = [
        event for event in traces if event.get("type") == "cost_cap_exceeded"
    ]
    _require(len(cap_events) == 2, f"cost_cap_exceeded 事件数异常：{cap_events}")
    complete_cap_event, stream_cap_event = cap_events
    _require(
        complete_cap_event.get("mode") == "complete"
        and complete_cap_event.get("purpose") == "drill"
        and complete_cap_event.get("trace_id") == "tr-cap-4"
        and complete_cap_event.get("provider") == provider.provider_name,
        f"complete cost_cap 事件字段异常：{complete_cap_event}",
    )
    _require(
        math.isclose(float(complete_cap_event.get("spent_rmb")), 0.012, abs_tol=1e-9)
        and math.isclose(float(complete_cap_event.get("cap_rmb")), cap_rmb, abs_tol=1e-9),
        f"complete cost_cap spent/cap 异常：{complete_cap_event}",
    )
    _require(
        stream_cap_event.get("mode") == "stream"
        and stream_cap_event.get("purpose") == "explain"
        and stream_cap_event.get("trace_id") == "tr-cap-stream",
        f"stream cost_cap 事件字段异常：{stream_cap_event}",
    )
    _require(
        math.isclose(float(stream_cap_event.get("spent_rmb")), 0.012, abs_tol=1e-9)
        and math.isclose(float(stream_cap_event.get("cap_rmb")), cap_rmb, abs_tol=1e-9),
        f"stream cost_cap spent/cap 异常：{stream_cap_event}",
    )

    # --- 3b) 环境变量 LLM_MAX_COST_RMB 路径 + Teacher.hint 触顶后 fallback ---
    env_provider = _CostingProvider(cost_rmb=cost_per_call)
    env_traces: list[dict[str, Any]] = []
    env_item = {
        "answer_type": 3,
        "stem": "Explain what is meant by resistance.",
        "answer": "Resistance measures the opposition of a component to electric current.",
        "answer_spec": json.dumps({"type": "short_text"}, ensure_ascii=False),
    }
    env_kp = {"id": 1, "title": "Heat"}
    env_material = _hint_material(env_kp)
    prior_env = os.environ.get("LLM_MAX_COST_RMB")
    with patch.dict(os.environ, {"LLM_MAX_COST_RMB": "0.004"}, clear=False):
        env_components = build_llm_components(
            provider=env_provider,
            trace_sink=env_traces.append,
            retry_delay_s=0,
        )
        _require(
            env_components.gateway.max_cost_rmb == 0.004,
            f"LLM_MAX_COST_RMB 未生效：{env_components.gateway.max_cost_rmb}",
        )
        first_hint = env_components.teacher.hint(
            env_item, env_kp, env_material, {}, 1
        )
        _require(bool(first_hint.strip()), "env cap 内第一次 hint 应成功")
        _require(
            math.isclose(
                env_components.gateway.spent_cost_rmb, 0.004, abs_tol=1e-9
            ),
            f"env cap spent 异常：{env_components.gateway.spent_cost_rmb}",
        )
        second_blocked = False
        second_retryable: bool | None = None
        try:
            env_components.teacher.hint(env_item, env_kp, env_material, {}, 1)
        except LLMError as exc:
            second_blocked = "cost cap exceeded" in str(exc)
            second_retryable = bool(exc.retryable)
        _require(
            second_blocked and second_retryable is False,
            f"env cap 第 2 次 hint 未拦截：{second_blocked}/{second_retryable}",
        )
        _require(
            env_provider.complete_calls == 1,
            f"env cap 触顶后 provider 调用数异常：{env_provider.complete_calls}",
        )
        env_hint_fallback = generate_hint(
            item=env_item,
            kp=env_kp,
            material=env_material,
            state={},
            hint_level=1,
            teacher=env_components.teacher,
            trace_id="tr-env-hint",
        )
        _require(
            env_hint_fallback == fallback_hint(env_item, 1, env_kp),
            f"env cap 后 hint 未降级：{env_hint_fallback!r}",
        )
        _require(env_provider.complete_calls == 1, "env cap 后 provider 仍被调用")
        env_cap_events = [
            event for event in env_traces if event.get("type") == "cost_cap_exceeded"
        ]
        _require(
            len(env_cap_events) == 2
            and all(event.get("purpose") == "hint" for event in env_cap_events),
            f"env cap 事件异常：{env_cap_events}",
        )
        _require(
            all(
                math.isclose(float(event.get("spent_rmb")), 0.004, abs_tol=1e-9)
                and math.isclose(float(event.get("cap_rmb")), 0.004, abs_tol=1e-9)
                for event in env_cap_events
            ),
            f"env cap spent/cap 异常：{env_cap_events}",
        )
    _require(
        os.environ.get("LLM_MAX_COST_RMB") == prior_env,
        "LLM_MAX_COST_RMB 环境变量未恢复",
    )

    # --- 3c) API 集成：planner 花完 cap，后续 explain/grader/hint 触顶并降级（无 500）---
    with tempfile.TemporaryDirectory(prefix="ait-drill-cost-") as tmp:
        tmp_path = Path(tmp)
        db_path = tmp_path / "ch23.sqlite"
        trace_path = tmp_path / "trace.jsonl"
        _seed_db_with_credits(db_path)
        item, kp = _fetch_short_text_practice_item(db_path)
        api_provider = _CostingProvider(cost_rmb=cost_per_call, planner_json=True)
        api_traces: list[dict[str, Any]] = []
        api_components = build_llm_components(
            provider=api_provider,
            max_cost_rmb=cost_per_call,
            retry_delay_s=0,
            trace_sink=api_traces.append,
        )
        app = create_app(
            str(db_path),
            teacher=api_components.teacher,
            grader=api_components.grader,
            planner=api_components.planner,
            trace_path=str(trace_path),
            ping_interval_s=0.2,
            legacy_planner_fallback=True,
        )
        client = TestClient(app)
        try:
            login = client.post("/api/auth/dev-login", json={})
            _require(login.status_code == 200, "cost drill dev-login 失败")
            opened_resp = client.post("/api/lessons", json={"chapter_id": "ch23"})
            _require(opened_resp.status_code == 200, "cost drill 开课失败")
            opened = opened_resp.json()
            lesson_id = str(opened["lesson_id"])
            initial_version = int(opened["snapshot"]["version"])
            action = {
                "type": "start",
                "action_id": str(uuid.uuid4()),
                "expected_version": initial_version,
            }
            events = _turn_via_testclient(client, lesson_id, action)
            turn_types = [event.get("type") for event in events]
            _require("error" not in turn_types, f"cost drill 出现 error 事件：{turn_types}")
            snapshot = events[-1]["snapshot"]
            _require(
                int(snapshot["version"]) == initial_version + 1,
                "cost drill version 未递增",
            )
            prompt = snapshot.get("prompt") or {}
            _require(prompt.get("kind") == "continue", f"cost drill prompt 异常：{prompt}")
            streamed = "".join(
                str(event.get("text") or "")
                for event in events
                if event.get("type") == "stream_delta"
            )
            timeline = snapshot.get("timeline") or []
            _require(
                bool(timeline) and timeline[-1].get("kind") == "explain",
                f"cost drill timeline 异常：{timeline}",
            )
            explain_text = str(timeline[-1].get("text") or "")
            _require(
                timeline[-1].get("incomplete") and "教材原文" in explain_text,
                f"cost drill explain 未降级：{explain_text!r}",
            )
            _require(streamed == explain_text, "cost drill 流式文本与 timeline 不一致")
            _require(
                api_provider.complete_calls == 1 and api_provider.stream_calls == 0,
                f"cost drill planner 后应立即触顶：complete={api_provider.complete_calls}, "
                f"stream={api_provider.stream_calls}",
            )
            session_id = _latest_session_id(db_path)
            values = _checkpoint_values(db_path, f"2:1:{session_id}")
            segments = values.get("explain_segments") or []
            planner_from_llm = bool(segments) and all(
                isinstance(segment, dict)
                and str(segment.get("title") or "").startswith("LLM 段")
                for segment in segments
            )
            _require(
                planner_from_llm,
                f"cost drill planner 未成功消费预算：{segments}",
            )

            grade_result = api_components.grader(
                item, "Resistance is the opposition.", trace_id="tr-cap-grade"
            )
            _require(
                int(grade_result.verdict) == int(Verdict.NEEDS_JUDGE),
                f"cost drill grader 未降级：{grade_result}",
            )
            _require(
                "cost cap exceeded" in str(grade_result.detail),
                f"cost drill grader detail 异常：{grade_result.detail!r}",
            )
            material = _hint_material(kp)
            api_hint = generate_hint(
                item=item,
                kp=kp,
                material=material,
                state={},
                hint_level=1,
                teacher=api_components.teacher,
                trace_id="tr-cap-hint",
            )
            _require(
                api_hint == fallback_hint(item, 1, kp),
                f"cost drill hint 未降级：{api_hint!r}",
            )
            _require(
                api_provider.complete_calls == 1 and api_provider.stream_calls == 0,
                "cost drill 触顶后 provider 仍被调用",
            )
            turn_events = turn_types
        finally:
            try:
                client.close()
            except Exception:
                pass
            app.state.service.close()

        api_llm_events = [
            event for event in api_traces if event.get("type") == "llm_call"
        ]
        api_success_events = [
            event for event in api_llm_events if "error" not in event
        ]
        _require(
            len(api_success_events) == 1
            and api_success_events[0].get("purpose") == "explain_plan"
            and math.isclose(
                float(api_success_events[0].get("cost_rmb")), cost_per_call, abs_tol=1e-9
            ),
            f"cost drill planner 成功事件异常：{api_success_events}",
        )
        api_cap_events = [
            event for event in api_traces if event.get("type") == "cost_cap_exceeded"
        ]
        api_cap_purposes = [event.get("purpose") for event in api_cap_events]
        _require(
            api_cap_purposes == ["explain", "judge", "hint"],
            f"cost drill cap 事件顺序/用途异常：{api_cap_purposes}",
        )
        _require(
            all(
                math.isclose(float(event.get("spent_rmb")), 0.004, abs_tol=1e-9)
                and math.isclose(float(event.get("cap_rmb")), 0.004, abs_tol=1e-9)
                for event in api_cap_events
            ),
            f"cost drill cap spent/cap 异常：{api_cap_events}",
        )

    wall_ms = (time.perf_counter() - started) * 1000
    metrics = {
        "cap_rmb": cap_rmb,
        "cost_per_call_rmb": cost_per_call,
        "calls_allowed": allowed_calls,
        "blocked_at_call": blocked_at_call,
        "spent_rmb": round(spent_rmb, 6),
        "remaining_rmb": round(remaining_rmb or 0.0, 6),
        "provider_complete_calls": provider.complete_calls,
        "provider_stream_calls": provider.stream_calls,
        "blocked_error": blocked_error,
        "blocked_retryable": blocked_retryable,
        "stream_blocked": stream_blocked,
        "cost_cap_exceeded_events": cap_events,
        "env_override": {
            "variable": "LLM_MAX_COST_RMB",
            "cap_rmb": 0.004,
            "hint_calls_allowed": 1,
            "blocked": True,
            "hint_fallback": True,
            "provider_complete_calls": env_provider.complete_calls,
            "cost_cap_exceeded_events": env_cap_events,
        },
        "fallback_integration": {
            "api_turn_events": turn_events,
            "snapshot_version": int(snapshot["version"]),
            "prompt_kind": prompt.get("kind"),
            "explain_fallback_text": explain_text,
            "planner_segments_from_llm": True,
            "planner_segment_count": len(segments),
            "grader_verdict": int(grade_result.verdict),
            "grader_detail": str(grade_result.detail),
            "hint_fallback": True,
            "provider_complete_calls": api_provider.complete_calls,
            "provider_stream_calls": api_provider.stream_calls,
            "cost_cap_exceeded_purposes": api_cap_purposes,
            "cost_cap_exceeded_events": api_cap_events,
        },
        "wall_ms": round(wall_ms, 2),
    }
    number = (
        f"cap ¥{cap_rmb:.4f}，放行 {allowed_calls} 次，spent ¥{spent_rmb:.4f}，"
        f"第 {blocked_at_call} 次被拦截，fallback OK"
    )
    return {
        "name": "cost_cap",
        "passed": True,
        "number": number,
        "metrics": metrics,
        "wall_ms": round(wall_ms, 2),
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

DRILLS: dict[str, Callable[[], dict[str, Any]]] = {
    "kill": drill_kill_resume,
    "timeout": drill_timeout_fallback,
    "cost_cap": drill_cost_cap,
}
DRILL_ORDER = ("kill", "timeout", "cost_cap")


def run_drill(name: str) -> dict[str, Any]:
    """运行单个演练；异常转成 passed=False，便于 CLI 汇总。"""
    fn = DRILLS[name]
    started = time.perf_counter()
    try:
        result = fn()
    except Exception as exc:  # noqa: BLE001 - CLI 需要报告所有失败
        wall_ms = (time.perf_counter() - started) * 1000
        message = f"{type(exc).__name__}: {exc}"
        return {
            "name": name,
            "passed": False,
            "number": f"FAILED: {message}",
            "metrics": {"error": message},
            "wall_ms": round(wall_ms, 2),
        }
    if "wall_ms" not in result:
        result["wall_ms"] = round((time.perf_counter() - started) * 1000, 2)
    return result


def run_all(only: str | None = None) -> dict[str, Any]:
    names = [only] if only else list(DRILL_ORDER)
    results = [run_drill(name) for name in names]
    return {
        "ok": all(bool(result.get("passed")) for result in results),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "drills": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="T8 reliability drills: kill/resume, LLM timeout fallback, cost cap (RMB)"
    )
    parser.add_argument(
        "--only",
        choices=list(DRILLS),
        help="只运行一个演练：kill | timeout | cost_cap",
    )
    parser.add_argument(
        "--json-out",
        help="可选：把汇总结果写入 JSON 文件",
    )
    args = parser.parse_args(argv)

    summary = run_all(args.only)

    print("T8 可靠性演练结果")
    print(f"{'drill':<10} {'status':<6} {'wall_ms':>9}  number")
    for result in summary["drills"]:
        status = "PASS" if result.get("passed") else "FAIL"
        print(
            f"{result['name']:<10} {status:<6} "
            f"{float(result.get('wall_ms', 0.0)):>9.1f}  {result['number']}"
        )
    print()
    print("数字：")
    for result in summary["drills"]:
        print(f"- {result['name']}: {result['number']}")
    if not summary["ok"]:
        for result in summary["drills"]:
            if not result.get("passed"):
                print(f"- {result['name']} error: {result['metrics'].get('error')}")

    if args.json_out:
        output_path = Path(args.json_out)
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"写入 JSON 失败：{exc}", file=sys.stderr)
            return 1
        print(f"JSON 已写入：{output_path}")

    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
