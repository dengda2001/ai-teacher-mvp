"""BFF 核心服务：认证、开课事务、TurnRunner（后台线程 + SSE 事件）、状态快照。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from app.plan_store import (
    DEFAULT_LANGUAGE,
    ensure_current_plan,
)
from app.seed import (
    CHAPTER_CODE,
    SCHEMA_VERSION,
    ensure_regrade_schema,
    ensure_review_schema,
    migrate_legacy_review,
    retire_legacy_drawing,
    seed_ch23,
)
from infra.sqlite.plan_store import ensure_plan_schema
from domain.repositories import Repos
from infra.sqlite import open_store
from llm.numeric_input import parse_quantity
from api.multipart import validate_parts
from runtime.teaching.contracts import RunContext
from runtime.teaching.graph import GraphDeps, build_graph
from runtime.teaching.nodes import regrade_original

from . import errors as errs
from .errors import ApiError
from .trace import read_trace_events, resolve_trace_path
from .view import (
    ENTRY_KIND_TO_LOG,
    PROMPT_SNAPSHOT_KIND,
    STAGE_BY_LAST_NODE,
    SnapshotBuilder,
    fields_from_spec,
    input_spec_from_item,
    iv_ext,
    iv_internal,
    kp_ext,
    kp_internal,
    lesson_offer,
    lesson_ext,
    lesson_internal,
    map_equations,
    map_visuals,
    new_entry_id,
    new_turn_id,
    prompt_action_ids,
    sanitize_entry_payload,
    verdict_str,
)

COOKIE_NAME = "ait_session"
CHAPTER_ALIASES = {"ch23": CHAPTER_CODE}

# T16 学生节奏辅助动作：复用既有 question 事件路径，不新增图事件类型。
REPHRASE_REQUEST_TEXT = (
    "请换一种讲法，用简单的话把这一段完整讲清楚，直接说明原因和结论，不要反问或留题。"
)
CHECK_STEP_GENERIC_TEXT = "请提示我这道题第一步从哪里开始，先不要给完整答案。"
CHECK_STEP_DRAFT_TEMPLATE = (
    "我想检查这一步做得对不对：{draft}。"
    "请只检查当前这一步，指出问题并给一点提示，先不要给完整答案。"
)
CHECK_STEP_DRAFT_MAX_CHARS = 1000

_REQUIRED_TABLES = {
    "tenant", "app_user", "subject", "chapter", "knowledge_point",
    "equation", "lesson_block", "visual", "item", "item_version",
    "lesson_product", "lesson_session", "credit_txn", "kp_progress",
    "answer", "event", "student_memory", "turn_idempotency", "turn_log",
}


def _now_ms() -> int:
    return int(time.time() * 1000)


def _db_needs_seed(db_path: str) -> bool:
    path = Path(db_path)
    if not path.exists():
        return True
    conn = sqlite3.connect(str(path))
    try:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        return not (_REQUIRED_TABLES.issubset(tables) and version >= SCHEMA_VERSION)
    except sqlite3.DatabaseError:
        return True
    finally:
        conn.close()


class TurnHandle:
    """TurnRunner 与 SSE 消费端之间的解耦缓冲。"""

    def __init__(self, turn_id: str, action_id: str, lesson_session_id: int) -> None:
        self.turn_id = turn_id
        self.action_id = action_id
        self.lesson_session_id = lesson_session_id
        self.events: list[dict[str, Any]] = []
        self.done = False
        self.cond = threading.Condition()

    def publish(self, event: dict[str, Any]) -> None:
        with self.cond:
            self.events.append(event)
            self.cond.notify_all()

    def finish(self) -> None:
        with self.cond:
            self.done = True
            self.cond.notify_all()

    def wait_events(
        self, index: int, timeout: float | None = None
    ) -> tuple[list[dict[str, Any]], bool]:
        with self.cond:
            if len(self.events) <= index and not self.done:
                self.cond.wait(timeout)
            return list(self.events[index:]), self.done


@dataclass
class TurnJob:
    lesson_session_id: int
    tenant_id: int
    student_id: int
    chapter_id: int
    turn_id: str
    action_id: str
    action: dict[str, Any]
    expected_version: int
    resume: dict[str, Any] | None
    pre_prompt: dict[str, Any] | None
    idempotency_row_id: int


class _RecordingGrader:
    """捕获判分结果（detail/score），供视图模型补全 detail。"""

    def __init__(self, inner: Any) -> None:
        self.inner = inner
        self.calls: list[dict[str, Any]] = []
        self.lock = threading.Lock()

    def __call__(self, item: dict[str, Any], submitted: str, *, trace_id: str | None = None):
        try:
            result = self.inner(item, submitted, trace_id=trace_id)
        except TypeError:
            result = self.inner(item, submitted)
        with self.lock:
            self.calls.append(
                {
                    "item_version_id": item.get("item_version_id"),
                    "result": result,
                    "submitted": submitted,
                }
            )
        return result

    def last_result(self) -> Any | None:
        with self.lock:
            if not self.calls:
                return None
            return self.calls[-1]["result"]

    def last_detail(self) -> str | None:
        result = self.last_result()
        if result is None:
            return None
        detail = getattr(result, "detail", None)
        if detail is None and isinstance(result, dict):
            detail = result.get("detail")
        if detail and str(detail).strip():
            return str(detail)
        return None


# ---------------------------------------------------------------------------
# Turn 执行上下文（流式事件 + 时间线条目捕获）
# ---------------------------------------------------------------------------

class _TurnExecution:
    def __init__(
        self,
        service: "BffService",
        store: Any,
        handle: TurnHandle,
        job: TurnJob,
        session_row: dict[str, Any],
        recorder: _RecordingGrader,
        initial_state: dict[str, Any],
    ) -> None:
        self.service = service
        self.store = store
        self.bff = store.bff
        self.handle = handle
        self.job = job
        self.session_row = session_row
        self.recorder = recorder
        self.session_id = job.lesson_session_id
        self.now_fn = service.now_fn
        self.view = SnapshotBuilder(store, session_row, int(self.now_fn()))
        self.logs = self.bff.list_turn_log(self.session_id)
        self.acc_state: dict[str, Any] = dict(initial_state or {})
        self.new_messages: list[Any] = []
        self._seen_message_ids: set[Any] = set()
        for msg in self.acc_state.get("messages") or []:
            self._seen_message_ids.add(self._message_key(msg))
        self.pending_entries: list[dict[str, Any]] = []
        self.open_streams: dict[str, dict[str, Any]] = {}
        self.stream_order: list[str] = []
        self.active_explain_id: str | None = None
        self.active_followup_id: str | None = None
        self.stream_count = 0
        self.last_interrupt: dict[str, Any] | None = None
        self.summary_message: str | None = None
        self.example_result: dict[str, Any] | None = None
        self.example_entry_done = False
        self.practice_entry_done = False
        self.review_entry_done = False
        self.pre_prompt = job.pre_prompt or {}
        self.pre_qid = iv_internal(self.pre_prompt.get("question_id"))
        self.committed = False
        self.terminal_emitted = False

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _message_key(message: Any) -> Any:
        mid = getattr(message, "id", None)
        return mid if mid is not None else id(message)

    @staticmethod
    def _message_text(message: Any) -> str:
        content = getattr(message, "content", None)
        if content is None and isinstance(message, dict):
            content = message.get("content")
        if isinstance(content, list):
            return "".join(str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in content)
        return "" if content is None else str(content)

    @staticmethod
    def _message_meta(message: Any) -> dict[str, Any]:
        rmeta = getattr(message, "response_metadata", None)
        if rmeta is None and isinstance(message, dict):
            rmeta = message.get("response_metadata")
        if isinstance(rmeta, dict):
            meta = rmeta.get("meta")
            if isinstance(meta, dict):
                return meta
        return {}

    def record_message(self, message: Any) -> None:
        key = self._message_key(message)
        if key in self._seen_message_ids:
            return
        self._seen_message_ids.add(key)
        self.new_messages.append(message)

    def emit(self, event_type: str, **fields: Any) -> dict[str, Any]:
        now = int(self.now_fn())
        seq = self.bff.allocate_event_seq(self.session_id)
        event: dict[str, Any] = {
            "type": event_type,
            "turn_id": self.job.turn_id,
            "seq": seq,
            "at_ms": now,
        }
        event.update(fields)
        self.handle.publish(event)
        return event

    def _next_stream_id(self) -> str:
        self.stream_count += 1
        return f"s_{self.job.turn_id}_{self.stream_count}"

    # ------------------------------------------------------------ streams
    def _open_explain_stream(
        self, segment_index: int, segment_id: str | None
    ) -> str:
        state = self.acc_state
        segments = state.get("explain_segments") or []
        segment: dict[str, Any] | None = None
        if isinstance(segments, list):
            if 0 <= segment_index < len(segments) and isinstance(segments[segment_index], dict):
                segment = segments[segment_index]
            else:
                for cand in segments:
                    if isinstance(cand, dict) and (
                        (segment_id is not None and cand.get("segment_id") == segment_id)
                    ):
                        segment = cand
                        break
        segment = segment or {}
        context_pack = state.get("context_pack") if isinstance(state.get("context_pack"), dict) else {}
        kp_int = kp_internal(state.get("kp_id"))
        if kp_int is None:
            kp_obj = context_pack.get("kp") if isinstance(context_pack, dict) else None
            if isinstance(kp_obj, dict) and kp_obj.get("id") is not None:
                kp_int = int(kp_obj["id"])
        kp_external = kp_ext(kp_int)
        kp_title = None
        kp_obj = context_pack.get("kp") if isinstance(context_pack, dict) else None
        if isinstance(kp_obj, dict) and kp_obj.get("title"):
            kp_title = str(kp_obj["title"])
        if not kp_title and kp_int is not None:
            kp_row = self.view.kp_row(kp_int)
            if kp_row and kp_row.get("title"):
                kp_title = str(kp_row["title"])
        total = len(segments) if isinstance(segments, list) and segments else 1
        seg_id = segment.get("segment_id") or segment_id or f"{kp_external or 'kp'}:s{segment_index + 1}"
        seg_obj: dict[str, Any] = {
            "id": str(seg_id),
            "index": segment_index + 1,
            "total": int(total),
        }
        if segment.get("title"):
            seg_obj["title"] = str(segment["title"])
        if segment.get("goal"):
            seg_obj["goal"] = str(segment["goal"])
        segment_list = (
            [item for item in segments if isinstance(item, dict)]
            if isinstance(segments, list)
            else []
        )
        visuals = map_visuals(
            context_pack,
            segment,
            segments=segment_list,
            segment_index=segment_index,
        )
        equations = map_equations(
            context_pack,
            segment,
            segments=segment_list,
            segment_index=segment_index,
        )
        stream_id = self._next_stream_id()
        entry_id = new_entry_id()
        header: dict[str, Any] = {
            "stream_id": stream_id,
            "entry_id": entry_id,
            "kind": "explain",
        }
        if kp_external:
            header["kp_id"] = kp_external
        if kp_title:
            header["kp_title"] = kp_title
        header["segment"] = seg_obj
        header["visuals"] = visuals
        header["equations"] = equations
        entry: dict[str, Any] = {
            "id": entry_id,
            "at_ms": int(self.now_fn()),
            "kind": "explain",
            "kp_id": kp_external or "",
            "kp_title": kp_title or "",
            "segment_id": seg_obj["id"],
            "segment_index": segment_index + 1,
            "segment_total": int(total),
        }
        if seg_obj.get("title"):
            entry["title"] = seg_obj["title"]
        if seg_obj.get("goal"):
            entry["goal"] = seg_obj["goal"]
        entry["text"] = ""
        entry["visuals"] = visuals
        entry["equations"] = equations
        self.pending_entries.append(entry)
        self.open_streams[stream_id] = {
            "kind": "explain",
            "id": stream_id,
            "entry": entry,
            "buffer": [],
            "segment_index": segment_index,
            "segment_id": segment_id,
        }
        self.stream_order.append(stream_id)
        self.active_explain_id = stream_id
        self.emit("stream_started", stream=header)
        return stream_id

    def _open_followup_stream(
        self, last_node: Any, question: str
    ) -> str:
        stage = STAGE_BY_LAST_NODE.get(str(last_node), "explain")
        stream_id = self._next_stream_id()
        entry_id = new_entry_id()
        header: dict[str, Any] = {
            "stream_id": stream_id,
            "entry_id": entry_id,
            "kind": "followup",
            "question": question,
            "stage": stage,
        }
        kp_external, _ = self.view._kp_info(self.acc_state)
        entry: dict[str, Any] = {
            "id": entry_id,
            "at_ms": int(self.now_fn()),
            "kind": "followup",
            "question": question,
            "answer": "",
            "stage": stage,
            "_meta": {"last_node": last_node},
        }
        if kp_external:
            entry["kp_id"] = kp_external
        self.pending_entries.append(entry)
        self.open_streams[stream_id] = {
            "kind": "followup",
            "id": stream_id,
            "entry": entry,
            "buffer": [],
        }
        self.stream_order.append(stream_id)
        self.active_followup_id = stream_id
        self.emit("stream_started", stream=header)
        return stream_id

    def on_explain_chunk(self, chunk: dict[str, Any]) -> None:
        text = str(chunk.get("text") or "")
        if not text:
            return
        stream_id = self.active_explain_id
        if stream_id is None:
            try:
                segment_index = int(chunk.get("segment_index", 0) or 0)
            except (TypeError, ValueError):
                segment_index = 0
            stream_id = self._open_explain_stream(
                segment_index, chunk.get("segment_id")
            )
        stream = self.open_streams.get(stream_id)
        if stream is None:
            return
        stream["buffer"].append(text)
        stream["entry"]["text"] = "".join(stream["buffer"])
        self.emit("stream_delta", stream_id=stream_id, text=text)

    def on_followup_chunk(self, chunk: dict[str, Any]) -> None:
        text = str(chunk.get("text") or "")
        if not text:
            return
        stream_id = self.active_followup_id
        if stream_id is None:
            last_node = chunk.get("last_node") or self.acc_state.get("last_node")
            question = ""
            action = self.job.action
            if action.get("type") == "question" and isinstance(action.get("text"), str):
                question = action["text"].strip()
            if not question:
                question = str(self.acc_state.get("pending_question") or "").strip()
            stream_id = self._open_followup_stream(last_node, question)
        stream = self.open_streams.get(stream_id)
        if stream is None:
            return
        stream["buffer"].append(text)
        stream["entry"]["answer"] = "".join(stream["buffer"])
        self.emit("stream_delta", stream_id=stream_id, text=text)

    def close_stream(self, stream_id: str, final_text: str | None = None) -> None:
        stream = self.open_streams.pop(stream_id, None)
        if stream is None:
            return
        entry = stream["entry"]
        buffer_text = "".join(stream.get("buffer") or [])
        chosen = final_text if final_text is not None and str(final_text).strip() else buffer_text
        if stream["kind"] == "explain":
            entry["text"] = chosen
            if self.active_explain_id == stream_id:
                self.active_explain_id = None
        else:
            entry["answer"] = chosen
            if self.active_followup_id == stream_id:
                self.active_followup_id = None
        replacement = {"replacement_text": chosen} if chosen != buffer_text else {}
        self.emit("stream_ended", stream_id=stream_id, **replacement)

    def close_all_streams(self) -> None:
        for stream_id in list(self.open_streams.keys()):
            self.close_stream(stream_id, None)

    # ------------------------------------------------------------ updates
    def _merge_update(self, update: Any) -> dict[str, Any] | None:
        if not isinstance(update, dict):
            return None
        for key, value in update.items():
            if key == "messages" and isinstance(value, list):
                for message in value:
                    self.record_message(message)
                existing = self.acc_state.get("messages")
                if isinstance(existing, list):
                    self.acc_state["messages"] = existing + list(value)
                else:
                    self.acc_state["messages"] = list(value)
            else:
                self.acc_state[key] = value
        return update

    def handle_update_chunk(self, chunk: dict[str, Any]) -> None:
        if "__interrupt__" in chunk:
            interrupts = chunk.get("__interrupt__")
            if interrupts:
                try:
                    first = interrupts[0]
                except (TypeError, KeyError):
                    first = interrupts
                value = getattr(first, "value", first)
                if isinstance(value, dict):
                    self.last_interrupt = value
        for node, update in chunk.items():
            if node == "__interrupt__":
                continue
            if update is None:
                continue
            merged = self._merge_update(update)
            if node == "explain_kp" and isinstance(merged, dict):
                messages = merged.get("messages") or []
                message = None
                for cand in messages:
                    if self._message_meta(cand).get("kind") == "explain":
                        message = cand
                        break
                if message is None and messages:
                    message = messages[-1]
                self._finalize_explain_message(message)
                if message and self._message_meta(message).get("incomplete"):
                    self.pending_entries[-1]["incomplete"] = True
            elif node == "followup_agent" and isinstance(merged, dict):
                messages = merged.get("messages") or []
                message = None
                for cand in messages:
                    if self._message_meta(cand).get("kind") == "followup":
                        message = cand
                        break
                if message is None and messages:
                    message = messages[-1]
                self._finalize_followup_message(message)
                if message and self._message_meta(message).get("incomplete"):
                    self.pending_entries[-1]["incomplete"] = True
                diagnosis = (merged.get("last_verdict") or {}).get("diagnosis")
                if diagnosis and self.pending_entries and self.pending_entries[-1]["kind"] == "followup":
                    self.pending_entries[-1]["_meta"]["diagnosis"] = diagnosis
            elif node == "example_grade" and isinstance(merged, dict):
                result = merged.get("example_result")
                if isinstance(result, dict):
                    self.example_result = result
            elif node == "example_solution" and isinstance(merged, dict):
                self._create_example_entry(merged)
            elif node == "grade" and isinstance(merged, dict):
                self._create_practice_entry(merged)
            elif node == "review_grade" and isinstance(merged, dict):
                self._create_review_entry(merged)
            elif node == "summary" and isinstance(merged, dict):
                messages = merged.get("messages") or []
                for cand in messages:
                    if self._message_meta(cand).get("kind") == "summary":
                        self.summary_message = self._message_text(cand)
                        break

    def _finalize_explain_message(self, message: Any) -> None:
        if message is None:
            if self.active_explain_id is not None:
                self.close_stream(self.active_explain_id, None)
            return
        text = self._message_text(message)
        meta = self._message_meta(message)
        if self.active_explain_id is not None:
            self.close_stream(self.active_explain_id, text if text.strip() else None)
            return
        if not text.strip():
            return
        try:
            segment_index = int(meta.get("segment_index", 0) or 0)
        except (TypeError, ValueError):
            segment_index = 0
        stream_id = self._open_explain_stream(
            segment_index, meta.get("segment_id")
        )
        stream = self.open_streams.get(stream_id)
        if stream is not None:
            stream["buffer"].append(text)
            stream["entry"]["text"] = text
            self.emit("stream_delta", stream_id=stream_id, text=text)
        self.close_stream(stream_id, text)

    def _finalize_followup_message(self, message: Any) -> None:
        if message is None:
            if self.active_followup_id is not None:
                self.close_stream(self.active_followup_id, None)
            return
        text = self._message_text(message)
        if self.active_followup_id is not None:
            self.close_stream(self.active_followup_id, text if text.strip() else None)
            return
        if not text.strip():
            return
        meta = self._message_meta(message)
        last_node = meta.get("last_node") or self.acc_state.get("last_node")
        action = self.job.action
        question = ""
        if action.get("type") == "question" and isinstance(action.get("text"), str):
            question = action["text"].strip()
        if not question:
            question = str(self.acc_state.get("pending_question") or "").strip()
        stream_id = self._open_followup_stream(last_node, question)
        stream = self.open_streams.get(stream_id)
        if stream is not None:
            stream["buffer"].append(text)
            stream["entry"]["answer"] = text
            self.emit("stream_delta", stream_id=stream_id, text=text)
        self.close_stream(stream_id, text)

    # ------------------------------------------------------------ timeline entries
    def _last_grader_detail(self) -> str | None:
        return self.recorder.last_detail()

    def _last_grader_verdict_score_detail(self) -> tuple[str, float | None, str | None]:
        result = self.recorder.last_result()
        if result is None:
            return "not_graded", None, None
        verdict = getattr(result, "verdict", None)
        score = getattr(result, "score", None)
        detail = getattr(result, "detail", None)
        if isinstance(result, dict):
            verdict = result.get("verdict", verdict)
            score = result.get("score", score)
            detail = result.get("detail", detail)
        detail_text = str(detail) if detail and str(detail).strip() else None
        return verdict_str(verdict), score, detail_text

    def _solution_for_item(self, qid: int | None) -> dict[str, Any]:
        item = self.view.item_row(qid)
        text = ""
        steps: list[str] = []
        if item:
            text = str(item.get("answer") or "")
            raw_steps = item.get("solution_steps")
            if isinstance(raw_steps, str) and raw_steps.strip():
                try:
                    raw_steps = json.loads(raw_steps)
                except json.JSONDecodeError:
                    raw_steps = [raw_steps]
            if isinstance(raw_steps, list):
                steps = [str(step) for step in raw_steps if step is not None and str(step).strip()]
            explanation = item.get("explanation")
            if not text and explanation:
                text = str(explanation)
        if not text or not steps:
            message = None
            for cand in reversed(self.new_messages):
                if self._message_meta(cand).get("kind") == "solution":
                    message = cand
                    break
            if message is not None:
                content = self._message_text(message)
                if not text:
                    text = content
                if not steps:
                    parsed: list[str] = []
                    for line in content.splitlines():
                        match = re.match(r"^\s*\d+\.\s*(.+?)\s*$", line)
                        if match:
                            parsed.append(match.group(1))
                    if parsed:
                        steps = parsed
        return {"text": text, "steps": steps}

    def _create_example_entry(self, update: dict[str, Any]) -> None:
        if self.example_entry_done:
            return
        action = self.job.action
        action_type = action.get("type")
        if action_type not in ("submit", "skip"):
            return
        if self.pre_prompt.get("kind") != "question" or self.pre_prompt.get("stage") != "example":
            return
        self.example_entry_done = True
        qid = self.pre_qid
        item = self.view.item_row(qid)
        stem = str(self.pre_prompt.get("stem") or (item or {}).get("stem") or "")
        input_spec = self.pre_prompt.get("input") or input_spec_from_item(item)
        skipped = action_type == "skip"
        submitted: dict[str, Any] | None = None
        if not skipped:
            raw_input = action.get("input")
            submitted = raw_input if isinstance(raw_input, dict) else {}
        self_check: dict[str, Any] | None = None
        if not skipped:
            if isinstance(self.example_result, dict):
                verdict = verdict_str(self.example_result.get("verdict"))
                score = self.example_result.get("score")
                detail = self.example_result.get("detail")
            else:
                verdict, score, detail = self._last_grader_verdict_score_detail()
            self_check = {"verdict": verdict}
            if detail and str(detail).strip():
                self_check["detail"] = str(detail)
            if score is not None:
                self_check["score"] = score
        entry: dict[str, Any] = {
            "id": new_entry_id(),
            "at_ms": int(self.now_fn()),
            "kind": "example",
            "question_id": iv_ext(qid),
            "stem": stem,
            "input": input_spec,
            "submitted": submitted,
            "skipped": skipped,
            "self_check": self_check,
            "solution": self._solution_for_item(qid),
            "_meta": {"item_version_id": qid},
        }
        self.pending_entries.append(entry)

    def _create_practice_entry(self, update: dict[str, Any]) -> None:
        if self.practice_entry_done:
            return
        action = self.job.action
        if action.get("type") != "submit":
            return
        if self.pre_prompt.get("kind") != "question" or self.pre_prompt.get("stage") != "practice":
            return
        self.practice_entry_done = True
        qid = self.pre_qid
        item = self.view.item_row(qid)
        stem = str(self.pre_prompt.get("stem") or (item or {}).get("stem") or "")
        input_spec = self.pre_prompt.get("input") or input_spec_from_item(item)
        lv = update.get("last_verdict") or self.acc_state.get("last_verdict") or {}
        verdict = verdict_str(lv.get("verdict"))
        feedback = str(
            update.get("last_feedback") or self.acc_state.get("last_feedback") or ""
        )
        detail = self._last_grader_detail()
        try:
            hint_level = int(self.acc_state.get("hint_level") or 0)
        except (TypeError, ValueError):
            hint_level = 0
        hint_text = self.acc_state.get("hint_text")
        try:
            attempt_current = int(self.acc_state.get("answer_attempt") or 1)
        except (TypeError, ValueError):
            attempt_current = 1
        hints = self.view.gather_hints(
            iv_ext(qid),
            attempt_current,
            self.logs,
            extra=(hint_level, hint_text) if hint_level > 0 and hint_text else None,
        )
        raw_input = action.get("input")
        submitted = raw_input if isinstance(raw_input, dict) else {}
        entry: dict[str, Any] = {
            "id": new_entry_id(),
            "at_ms": int(self.now_fn()),
            "kind": "practice",
            "question_id": iv_ext(qid),
            "stem": stem,
            "input": input_spec,
            "submitted": submitted,
            "verdict": verdict,
        }
        if detail:
            entry["detail"] = detail
        entry.update(
            {
                "feedback": feedback,
                "hint_level": hint_level,
                "hints": hints,
                "attempt": {"current": attempt_current, "max": 2},
                "_meta": {"item_version_id": qid, "submission_id": lv.get("submission_id")},
            }
        )
        if lv.get("diagnosis"):
            entry["_meta"]["diagnosis"] = lv["diagnosis"]
        if lv.get("support"):
            entry["support"] = lv["support"]
        self.pending_entries.append(entry)

    def _create_review_entry(self, update: dict[str, Any]) -> None:
        if self.review_entry_done:
            return
        action = self.job.action
        if action.get("type") != "submit":
            return
        if self.pre_prompt.get("kind") != "question" or self.pre_prompt.get("stage") != "review":
            return
        self.review_entry_done = True
        rr = update.get("review_result")
        if not isinstance(rr, dict):
            rr = self.acc_state.get("review_result") or {}
        qid = rr.get("item_version_id")
        if qid is None:
            qid = self.pre_qid
        qid_int = iv_internal(qid)
        item = self.view.item_row(qid_int)
        stem = str(self.pre_prompt.get("stem") or (item or {}).get("stem") or "")
        input_spec = self.pre_prompt.get("input") or input_spec_from_item(item)
        raw_input = action.get("input")
        submitted = raw_input if isinstance(raw_input, dict) else {}
        verdict = verdict_str(rr.get("verdict"))
        feedback = str(rr.get("feedback") or update.get("last_feedback") or "")
        entry: dict[str, Any] = {
            "id": new_entry_id(),
            "at_ms": int(self.now_fn()),
            "kind": "review",
            "question_id": iv_ext(qid_int if qid_int is not None else qid),
            "stem": stem,
            "input": input_spec,
            "submitted": submitted,
            "verdict": verdict,
        }
        detail = rr.get("detail")
        if detail and str(detail).strip():
            entry["detail"] = str(detail)
        entry["feedback"] = feedback
        entry["attempt"] = {"current": 1, "max": 1}
        entry["_meta"] = {"item_version_id": qid_int}
        self.pending_entries.append(entry)

    def _summary_text_from_messages(self, final_state: dict[str, Any]) -> str | None:
        if self.summary_message is not None:
            return self.summary_message
        for message in reversed(self.new_messages):
            if self._message_meta(message).get("kind") == "summary":
                return self._message_text(message)
        for message in reversed(final_state.get("messages") or []):
            if self._message_meta(message).get("kind") == "summary":
                return self._message_text(message)
        return None

    # ------------------------------------------------------------ finalization
    def build_and_commit(self, graph: Any, config: dict[str, Any]) -> dict[str, Any]:
        # merge final state + scan any uncaptured messages
        try:
            state_snapshot = graph.get_state(config)
            final_state = dict(state_snapshot.values or {})
            interrupts = getattr(state_snapshot, "interrupts", None)
        except Exception:
            state_snapshot = None
            final_state = dict(self.acc_state)
            interrupts = None
        for message in final_state.get("messages") or []:
            self.record_message(message)
        self.acc_state = final_state
        if self.last_interrupt is None and interrupts:
            try:
                first = interrupts[0]
            except (TypeError, IndexError):
                first = None
            if first is not None:
                value = getattr(first, "value", first)
                if isinstance(value, dict):
                    self.last_interrupt = value
        self.close_all_streams()

        now = int(self.now_fn())
        fresh_session = self.store.repos.sessions.get(self.session_id) or self.session_row
        old_version = int(fresh_session.get("version", 0) or 0)
        new_version = old_version + 1
        builder = SnapshotBuilder(self.store, fresh_session, now)

        if self.last_interrupt is not None:
            prompt, prompt_meta = builder.build_prompt(
                self.last_interrupt,
                final_state,
                self.logs,
                detail_override=self._last_grader_detail(),
            )
        else:
            summary_text = self._summary_text_from_messages(final_state)
            prompt, summary_entry = builder.build_summary(
                final_state, summary_text, self.logs
            )
            # 同一 turn 的 summary 总是在最后
            self.pending_entries.append(summary_entry)
            prompt_meta = {}

        log_entries: list[dict[str, Any]] = []
        for entry in self.pending_entries:
            kind_name = entry.get("kind")
            if kind_name not in ENTRY_KIND_TO_LOG:
                continue
            payload = sanitize_entry_payload(entry)
            meta = entry.get("_meta") if isinstance(entry.get("_meta"), dict) else {}
            if meta.get("submission_id"):
                payload["_submission_id"] = meta["submission_id"]
            if meta.get("diagnosis"):
                payload["_diagnosis"] = meta["diagnosis"]
            if kind_name in ("practice", "review"):
                qid_int = iv_internal(entry.get("question_id"))
                if meta.get("item_version_id") is not None:
                    payload["item_version_id"] = meta["item_version_id"]
                elif qid_int is not None:
                    payload["item_version_id"] = qid_int
            if kind_name == "explain":
                payload.setdefault("index", entry.get("segment_index"))
                payload.setdefault("total", entry.get("segment_total"))
            if kind_name == "followup" and meta.get("last_node") is not None:
                payload["last_node"] = meta["last_node"]
            log_entries.append(
                {
                    "kind": ENTRY_KIND_TO_LOG[kind_name],
                    "entry_id": entry["id"],
                    "payload": payload,
                    "at_ms": int(entry.get("at_ms") or now),
                }
            )
        prompt_payload = dict(prompt)
        prompt_payload["_meta"] = {
            "at_ms": now,
            "review_deadline_ms": prompt_meta.get("review_deadline_ms"),
            "turn_id": self.job.turn_id,
        }
        prompt_log_entry = {
            "kind": PROMPT_SNAPSHOT_KIND,
            "prompt_id": prompt.get("prompt_id"),
            "payload": prompt_payload,
            "at_ms": now,
        }
        snapshot = builder.build_snapshot(
            prompt=prompt,
            prompt_meta=prompt_meta,
            version=new_version,
            extra_timeline=self.pending_entries,
            logs=self.logs,
            in_progress_turn_id=None,
            server_time_ms=now,
        )
        if prompt.get("kind") == "summary":
            prompt_payload["_meta"]["progress"] = snapshot["progress"]
        snapshot_json = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
        try:
            self.bff.commit_turn_success(
                tenant_id=self.job.tenant_id,
                lesson_session_id=self.session_id,
                action_id=self.job.action_id,
                turn_id=self.job.turn_id,
                expected_version=old_version,
                new_version=new_version,
                entries=log_entries,
                prompt_snapshot=prompt_log_entry,
                snapshot_json=snapshot_json,
                now_ms=now,
            )
        except Exception:
            # 保留已构建好的提交内容：同一 action_id 失败重试可直接补提交，
            # 避免 checkpoint 已推进但重新 resume 图失败/重复判分。
            try:
                self.service._failed_commits[(self.session_id, self.job.action_id)] = {
                    "old_version": old_version,
                    "new_version": new_version,
                    "entries": log_entries,
                    "prompt_snapshot": prompt_log_entry,
                    "snapshot": snapshot,
                    "now_ms": now,
                }
            except Exception:
                pass
            raise
        self.committed = True
        self.emit("prompt", prompt=snapshot["prompt"])
        self.emit("turn_completed", snapshot=snapshot)
        self.terminal_emitted = True
        return snapshot

    def emit_failure(self) -> None:
        self.close_all_streams()
        now = int(self.now_fn())
        try:
            self.bff.mark_idempotency_failed(
                self.job.idempotency_row_id, now_ms=now
            )
        except Exception:
            pass
        try:
            fresh_session = self.store.repos.sessions.get(self.session_id) or self.session_row
            snapshot = self.service._build_snapshot_for_session(
                self.store, fresh_session, now
            )
        except Exception:
            snapshot = {
                "lesson_id": lesson_ext(self.session_id),
                "status": "active",
                "version": int(self.session_row.get("version", 0) or 0),
                "server_time_ms": now,
                "chapter": {"id": "", "title": ""},
                "lesson": {
                    "started_at_ms": now,
                    "ends_at_ms": now,
                    "status": "active",
                },
                "progress": {
                    "kps": [],
                    "current_kp_id": None,
                    "chapter_complete": False,
                },
                "prompt": None,
                "timeline": [],
                "deadlines": [],
                "in_progress_turn_id": None,
            }
        error = {
            "code": "turn_failed",
            "message": "老师那边暂时出了点问题，你的答案还在，可以直接重试。",
            "retryable": True,
        }
        self.emit("error", error=error)
        self.emit("turn_completed", snapshot=snapshot)
        self.terminal_emitted = True


# ---------------------------------------------------------------------------
# BffService
# ---------------------------------------------------------------------------

class BffService:
    def __init__(
        self,
        db_path: str | Path = "data/ch23.sqlite",
        *,
        teacher: Any = None,
        grader: Any = None,
        planner: Any = None,
        now_fn: Callable[[], int] | None = None,
        checkpointer: Any | None = None,
        graph_builder: Callable[[GraphDeps], Any] = build_graph,
        ping_interval_s: float = 15.0,
        dev_mode: bool = True,
        demo_student_id: int = 2,
        session_secret: str | None = None,
        allowed_origins: list[str] | None = None,
        trace_path: str | Path | None = None,
        auto_seed: bool = True,
        plan_language: str | None = None,
        legacy_planner_fallback: bool = False,
    ) -> None:
        self.db_path = str(db_path)
        self.auto_seed = auto_seed
        if auto_seed and _db_needs_seed(self.db_path):
            seed_ch23(self.db_path)
        elif auto_seed:
            migrate_legacy_review(self.db_path)
            retire_legacy_drawing(self.db_path)
        self.plan_language = plan_language or os.environ.get("AIT_PLAN_LANGUAGE") or DEFAULT_LANGUAGE
        self.legacy_planner_fallback = bool(legacy_planner_fallback)
        with self._store() as store:
            ensure_regrade_schema(store.conn)
            ensure_review_schema(store.conn)
            ensure_plan_schema(store.conn)
        self.now_fn = now_fn or _now_ms
        self.teacher = teacher
        self.grader = grader
        self.planner = planner
        self.graph_builder = graph_builder
        self.ping_interval_s = float(ping_interval_s)
        self.dev_mode = bool(dev_mode)
        self.demo_student_id = int(demo_student_id)
        self.session_secret = (
            session_secret
            or os.environ.get("AIT_SESSION_SECRET")
            or "ait-dev-session-secret-change-me"
        )
        self._own_checkpointer_conn: sqlite3.Connection | None = None
        if checkpointer is not None:
            self.checkpointer = checkpointer
        else:
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.execute("PRAGMA busy_timeout = 10000")
            conn.execute("PRAGMA journal_mode = WAL")
            self._own_checkpointer_conn = conn
            self.checkpointer = SqliteSaver(conn)
            self.checkpointer.setup()
        # 初始化 DB 的 WAL / busy_timeout
        try:
            conn = sqlite3.connect(self.db_path)
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA busy_timeout = 10000")
            conn.close()
        except sqlite3.DatabaseError:
            pass
        self.trace_path = resolve_trace_path(trace_path)
        self.allowed_origins = {
            origin.rstrip("/")
            for origin in (
                allowed_origins
                or os.environ.get(
                    "AIT_ALLOWED_ORIGINS",
                    "http://localhost:5173,http://127.0.0.1:5173,"
                    "http://localhost:8100,http://127.0.0.1:8100",
                ).split(",")
            )
            if origin and origin.strip()
        }
        self.state_lock = threading.Lock()
        self.regrading: set[int] = set()
        self.open_lock = threading.Lock()
        self.active_turns: dict[int, TurnHandle] = {}
        self._failed_commits: dict[tuple[int, str], dict[str, Any]] = {}

    def close(self) -> None:
        if self._own_checkpointer_conn is not None:
            try:
                self._own_checkpointer_conn.close()
            except Exception:
                pass
            self._own_checkpointer_conn = None

    @contextmanager
    def _store(self) -> Iterator[Any]:
        store = open_store(self.db_path)
        try:
            yield store
        finally:
            store.close()

    # ------------------------------------------------------------ auth
    def _sign(self, payload: str) -> str:
        return hmac.new(
            self.session_secret.encode("utf-8"),
            payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def make_session_cookie(self, student_id: int, now_ms: int | None = None) -> str:
        exp = int((now_ms if now_ms is not None else self.now_fn()) / 1000) + 7 * 24 * 3600
        payload = f"{int(student_id)}.{exp}"
        sig = self._sign(payload)
        token = f"{payload}.{sig}".encode("utf-8")
        return base64.urlsafe_b64encode(token).decode("ascii").rstrip("=")

    def read_session_cookie(self, value: str | None, now_ms: int | None = None) -> int | None:
        if not value:
            return None
        try:
            padding = "=" * (-len(value) % 4)
            decoded = base64.urlsafe_b64decode(value + padding).decode("utf-8")
            parts = decoded.rsplit(".", 2)
            if len(parts) != 3:
                return None
            sid_text, exp_text, sig = parts
            payload = f"{sid_text}.{exp_text}"
            expected = self._sign(payload)
            if not hmac.compare_digest(sig, expected):
                return None
            exp = int(exp_text)
            now_s = int((now_ms if now_ms is not None else self.now_fn()) / 1000)
            if exp < now_s:
                return None
            return int(sid_text)
        except Exception:
            return None

    def get_student(self, student_id: int) -> dict[str, Any] | None:
        with self._store() as store:
            row = store.bff.get_student(student_id)
            if row is None or int(row.get("status", 0) or 0) != 0:
                return None
            return row

    def me(self, student_id: int) -> dict[str, Any]:
        student = self.get_student(student_id)
        if student is None:
            raise errs.unauthorized()
        return {
            "student_id": str(student_id),
            "display_name": str(student.get("display_name") or ""),
        }

    def check_origin(
        self,
        *,
        origin: str | None,
        referer: str | None,
        scheme: str,
        host: str,
    ) -> bool:
        candidates: list[str] = []
        if origin:
            candidates.append(origin)
        elif referer:
            # Referer 取 scheme://host[:port]
            m = re.match(r"^(https?://[^/]+)", referer)
            if not m:
                return False
            candidates.append(m.group(1))
        else:
            # 非浏览器客户端（curl/测试）无 Origin/Referer；SameSite cookie 仍保护浏览器。
            return True
        same_origin = f"{scheme}://{host}".rstrip("/")
        allowed = set(self.allowed_origins)
        allowed.add(same_origin)
        for candidate in candidates:
            normalized = candidate.rstrip("/")
            if normalized in allowed:
                continue
            return False
        return True

    # ------------------------------------------------------------ snapshot helpers
    def _lesson_summary_content(self, store: Any, session_id: int, student_id: int) -> str | None:
        try:
            rows = store.repos.memory.list(student_id, kind=3)
        except Exception:
            return None
        for row in rows:
            if row.get("memory_key") == f"lesson_summary:{session_id}":
                content = row.get("content")
                return str(content) if content else None
        return None

    def _reconciled_settled(
        self,
        store: Any,
        session: dict[str, Any],
        now_ms: int,
        *,
        version: int | None = None,
        in_progress_turn_id: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], bool]:
        """已结算（ended/expired）但摘要尚未落 turn_log 时，从 DB/memory 重建 summary 视图。

        返回 (snapshot, prompt, entry, needs_commit)。
        """
        session_id = int(session["id"])
        student_id = int(session["student_id"])
        builder = SnapshotBuilder(store, session, now_ms)
        logs = store.bff.list_turn_log(session_id)
        latest_prompt, latest_meta = builder.latest_prompt_from_logs(logs)
        if isinstance(latest_prompt, dict) and latest_prompt.get("kind") == "summary":
            snap = builder.build_snapshot(
                version=version,
                logs=logs,
                in_progress_turn_id=in_progress_turn_id,
                server_time_ms=now_ms,
            )
            return snap, latest_prompt, {}, False
        summary_message = self._lesson_summary_content(store, session_id, student_id)
        prompt, entry = builder.build_summary(
            {},
            summary_message,
            logs,
        )
        snap = builder.build_snapshot(
            prompt=prompt,
            prompt_meta={},
            version=version,
            extra_timeline=[entry],
            logs=logs,
            in_progress_turn_id=in_progress_turn_id,
            server_time_ms=now_ms,
        )
        return snap, prompt, entry, True

    def _build_snapshot_for_session(
        self, store: Any, session: dict[str, Any], now_ms: int | None = None
    ) -> dict[str, Any]:
        now = int(self.now_fn()) if now_ms is None else int(now_ms)
        session_id = int(session["id"])
        settled = int(session.get("status", 1) or 0) in (3, 4)
        running = store.bff.get_running_turn(session_id)
        if settled and running is not None and session_id not in self.active_turns:
            # 崩溃遗留的 running 行：会话已结算且进程内无该 turn worker
            running = None
        if running is not None:
            base = store.bff.get_latest_completed(session_id)
            if base and base.get("result_snapshot"):
                try:
                    snap = json.loads(base["result_snapshot"])
                    if isinstance(snap, dict):
                        snap["server_time_ms"] = now
                        snap["in_progress_turn_id"] = running.get("turn_id")
                        return snap
                except (TypeError, json.JSONDecodeError):
                    pass
        if settled:
            snap, _prompt, _entry, _needs = self._reconciled_settled(
                store,
                session,
                now,
                in_progress_turn_id=running.get("turn_id") if running else None,
            )
            return snap
        builder = SnapshotBuilder(store, session, now)
        return builder.build_snapshot(
            in_progress_turn_id=running.get("turn_id") if running else None
        )

    def _recover_settled_turn(
        self,
        store: Any,
        session: dict[str, Any],
        row: dict[str, Any],
        now_ms: int,
    ) -> dict[str, Any]:
        """崩溃窗口恢复：session 已 ENDED 但该 turn 未提交，补提交 summary 快照。"""
        session_id = int(session["id"])
        snap, prompt, entry, needs_commit = self._reconciled_settled(
            store, session, now_ms
        )
        if not needs_commit:
            # 摘要已落库：仅确保幂等记录完成
            if int(row.get("status", 0) or 0) != 1:
                store.bff.mark_idempotency_completed(
                    int(row["id"]),
                    final_version=int(snap["version"]),
                    result_snapshot=json.dumps(snap, ensure_ascii=False, separators=(",", ":")),
                    now_ms=now_ms,
                )
            return snap
        old_version = int(session.get("version", 0) or 0)
        new_version = old_version + 1
        snap, prompt, entry, _ = self._reconciled_settled(
            store, session, now_ms, version=new_version
        )
        log_entries = [
            {
                "kind": ENTRY_KIND_TO_LOG["summary"],
                "entry_id": entry["id"],
                "payload": sanitize_entry_payload(entry),
                "at_ms": int(entry.get("at_ms") or now_ms),
            }
        ]
        prompt_payload = dict(prompt)
        prompt_payload["_meta"] = {
            "at_ms": now_ms,
            "review_deadline_ms": None,
            "progress": snap["progress"],
            "turn_id": row.get("turn_id"),
        }
        prompt_log_entry = {
            "kind": PROMPT_SNAPSHOT_KIND,
            "prompt_id": prompt.get("prompt_id"),
            "payload": prompt_payload,
            "at_ms": now_ms,
        }
        store.bff.commit_turn_success(
            tenant_id=int(session["tenant_id"]),
            lesson_session_id=session_id,
            action_id=str(row["action_id"]),
            turn_id=str(row["turn_id"]),
            expected_version=old_version,
            new_version=new_version,
            entries=log_entries,
            prompt_snapshot=prompt_log_entry,
            snapshot_json=json.dumps(snap, ensure_ascii=False, separators=(",", ":")),
            now_ms=now_ms,
        )
        return snap

    def _session_for_student(
        self, store: Any, student_id: int, lesson_id_raw: str
    ) -> dict[str, Any]:
        session_id = lesson_internal(lesson_id_raw)
        if session_id is None:
            raise errs.lesson_not_found()
        session = store.repos.sessions.get(session_id)
        if session is None or int(session.get("student_id", -1)) != int(student_id):
            raise errs.lesson_not_found()
        return session

    # ------------------------------------------------------------ open lesson
    def chapters(self, student_id: int) -> dict[str, Any]:
        chapters = []
        with self._store() as store:
            store.conn.execute("BEGIN")
            for row in store.bff.teachable_chapters(student_id):
                offer = lesson_offer(store.bff, student_id, row["id"])
                status = {"resume": "active", "completed": "completed", "normal": "available"}.get(
                    offer["kind"], "review"
                )
                chapters.append({
                    "chapter_id": row["code"], "title": row["title"],
                    "subject": row["subject"], "status": status, "next": offer,
                })
        return {"chapters": chapters}

    @staticmethod
    def _normalize_chapter(value: Any) -> str | None:
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise errs.invalid_input("chapter_id 必须是字符串。", field="chapter_id")
        text = value.strip()
        return CHAPTER_ALIASES.get(text, text)

    def open_lesson(
        self, student_id: int, chapter_id_raw: Any = None, *,
        remedial: bool = False, resume_only: bool = False,
    ) -> dict[str, Any]:
        for name, value in (("remedial", remedial), ("resume_only", resume_only)):
            if not isinstance(value, bool):
                raise errs.invalid_input("开课选项必须是布尔值。", field=name)
        if remedial and resume_only:
            raise errs.invalid_input("不能同时选择续课和新开巩固课。", field="remedial")
        chapter_code = self._normalize_chapter(chapter_id_raw)
        with self.open_lock:
            with self._store() as store:
                student = store.bff.get_student(student_id)
                if student is None or int(student.get("status", 0) or 0) != 0:
                    raise errs.unauthorized()
                chapters = store.bff.teachable_chapters(student_id)
                chapter = next(
                    (row for row in chapters if chapter_code is None or row["code"] == chapter_code),
                    None,
                )
                if chapter is None:
                    raise errs.chapter_not_available("未找到可教学的章节。")
                chapter_id = int(chapter["id"])
                now = int(self.now_fn())
                offer = lesson_offer(store.bff, student_id, chapter_id)
                if offer["kind"] == "resume":
                    active = store.repos.sessions.get_active(student_id, chapter_id)
                    if not active:
                        raise errs.chapter_not_available("课次已结束，请刷新章节目录。")
                    snapshot = self._build_snapshot_for_session(store, active, now)
                    return {"lesson_id": snapshot["lesson_id"], "created": False, "snapshot": snapshot}
                if resume_only:
                    raise errs.chapter_not_available("原课次已结束，请重新选择课程。")
                if offer["kind"] == "completed":
                    raise errs.chapter_complete()
                if offer["kind"] == "unavailable":
                    raise errs.chapter_not_available()
                if (offer["kind"] == "remedial") != remedial:
                    raise errs.chapter_not_available("学习进度已变化，请返回目录确认开课类型。")
                plan_version_id: int | None = None
                try:
                    plan_version = ensure_current_plan(
                        store.conn,
                        chapter_id,
                        language=self.plan_language,
                        now_ms=now,
                    )
                    if plan_version is not None:
                        plan_version_id = int(plan_version["id"])
                except Exception:
                    plan_version_id = None
                outcome, session = store.bff.open_lesson_atomic(
                    student_id=student_id,
                    chapter_id=chapter_id,
                    product_code="single_40min",
                    now_ms=now,
                    remedial=remedial,
                    plan_version_id=plan_version_id,
                    plan_limited=(
                        plan_version_id is None and not self.legacy_planner_fallback
                    ),
                )
                if outcome == "insufficient_credit":
                    raise errs.insufficient_credit()
                if outcome == "chapter_not_available":
                    raise errs.chapter_not_available()
                if outcome == "student_not_found":
                    raise errs.unauthorized()
                if outcome == "product_missing":
                    raise errs.internal_error("缺少 lesson_product=single_40min。")
                created = outcome == "created"
                if session is None:
                    raise errs.internal_error()
                fresh = store.repos.sessions.get(int(session["id"])) or session
                snapshot = self._build_snapshot_for_session(store, fresh, now)
                return {
                    "lesson_id": snapshot["lesson_id"],
                    "created": created,
                    "snapshot": snapshot,
                }

    def regrade(self, student_id: int, lesson_id: str, submission_id: str) -> dict[str, Any]:
        """Explicit recovery only. No new turn, submission, credit or lesson."""
        with self._store() as store:
            session = self._session_for_student(store, student_id, lesson_id)
            sid = int(session["id"])
            with self.state_lock:
                if sid in self.regrading or sid in self.active_turns or store.bff.get_running_turn(sid):
                    raise errs.turn_in_progress()
                rows = store.answers.lesson_regrades(student_id, sid)
                row = next((r for r in rows if r["submission_id"] == submission_id), None)
                if row is None:
                    raise errs.action_not_allowed("找不到可重判的原答。")
                self.regrading.add(sid)
            try:
                if store.steps.claim_regrade(submission_id, int(self.now_fn())):
                    item = store.items.by_version_id(row["item_version_id"])
                    verdict, score, feedback = regrade_original(
                        self.grader, item, row["submitted"], uuid.uuid4().hex
                    )
                    store.steps.finish_regrade(row, verdict, score, feedback, int(self.now_fn()))
                return self.get_state(student_id, lesson_id)
            finally:
                with self.state_lock:
                    self.regrading.discard(sid)

    def get_state(self, student_id: int, lesson_id_raw: str) -> dict[str, Any]:
        with self._store() as store:
            # Read lesson version, running turn and timeline from one SQLite snapshot.
            # Otherwise a turn may finish between reading the version and the turn.
            if not store.conn.in_transaction:
                store.conn.execute("BEGIN")
            session = self._session_for_student(store, student_id, lesson_id_raw)
            return self._build_snapshot_for_session(store, session)

    # ------------------------------------------------------------ turn validation
    @staticmethod
    def _action_not_allowed() -> ApiError:
        return errs.action_not_allowed()

    def _validate_action_legal(
        self,
        action: dict[str, Any],
        snapshot: dict[str, Any],
        session: dict[str, Any],
        now_ms: int,
    ) -> None:
        action_type = action.get("type")
        if not isinstance(action_type, str) or action_type not in (
            "start",
            "submit",
            "question",
            "hint",
            "continue",
            "retry",
            "skip",
            "rephrase",
            "check_step",
        ):
            raise errs.action_not_allowed()
        prompt = snapshot.get("prompt")
        status = snapshot.get("status")
        if action_type == "start":
            if (
                status == "active"
                and prompt is None
                and snapshot.get("in_progress_turn_id") is None
            ):
                return
            raise errs.action_not_allowed("当前状态不能开始新的一轮。")
        allowed = set(prompt_action_ids(prompt))
        if action_type in allowed:
            return
        if action_type == "continue":
            ends_at = session.get("ends_at")
            if (
                int(session.get("status", 1) or 0) == 1
                and ends_at is not None
                and now_ms >= int(ends_at)
            ):
                return
            if (
                isinstance(prompt, dict)
                and prompt.get("kind") in ("question", "feedback")
                and prompt.get("stage") == "review"
            ):
                return
        raise errs.action_not_allowed()

    def _build_resume(
        self, action: dict[str, Any], snapshot: dict[str, Any]
    ) -> dict[str, Any] | None:
        action_type = action.get("type")
        if action_type == "start":
            return None
        if action_type == "question":
            text = action.get("text")
            if not isinstance(text, str) or not text.strip():
                raise errs.invalid_input("问题不能为空。", field="text")
            return {"type": "question", "text": text.strip()}
        if action_type == "rephrase":
            current = next((entry for entry in reversed(snapshot.get("timeline", []))
                            if entry["kind"] != "followup"), None)
            if current and current["kind"] == "explain" and current.get("incomplete"):
                return {"type": "question", "text": REPHRASE_REQUEST_TEXT, "retry_segment": True}
            return {"type": "question", "text": REPHRASE_REQUEST_TEXT}
        if action_type == "check_step":
            draft = action.get("draft")
            summary = ""
            if draft is not None:
                if not isinstance(draft, str):
                    raise errs.invalid_input("draft 必须是字符串。", field="draft")
                if len(draft) > CHECK_STEP_DRAFT_MAX_CHARS:
                    raise errs.invalid_input("draft 不能超过 1000 字。", field="draft")
                summary = draft.strip()
            text = (
                CHECK_STEP_DRAFT_TEMPLATE.format(draft=summary)
                if summary
                else CHECK_STEP_GENERIC_TEXT
            )
            return {"type": "question", "text": text}
        if action_type == "submit":
            prompt = snapshot.get("prompt")
            if not isinstance(prompt, dict) or prompt.get("kind") != "question":
                raise errs.action_not_allowed()
            input_spec = prompt.get("input")
            if not isinstance(input_spec, dict):
                raise errs.invalid_input("当前题目缺少输入规格。", field="input")
            input_obj = action.get("input")
            if not isinstance(input_obj, dict):
                raise errs.invalid_input("缺少 input。", field="input")
            prompt_kind = input_spec.get("kind")
            kind = input_obj.get("kind")
            if kind != prompt_kind:
                raise errs.invalid_input("输入类型不匹配。", field="kind")
            if prompt_kind == "multi_part":
                parts = validate_parts(input_spec, input_obj.get("parts"))
                resume = {"type": "submit", "answer": json.dumps(parts, ensure_ascii=False)}
                if isinstance(action.get("think_s"), (int, float)):
                    resume["think_s"] = action["think_s"]
                return resume
            if prompt_kind == "numeric":
                values = input_obj.get("values")
                if not isinstance(values, dict):
                    raise errs.invalid_input("numeric 输入缺少 values。", field="values")
                units: dict[str, str] = {}
                for field in input_spec.get("fields") or []:
                    if isinstance(field, dict) and field.get("key") is not None:
                        units[str(field["key"])] = str(field.get("unit") or "")
                missing = [key for key in units if key not in values]
                if missing:
                    raise errs.invalid_input(
                        f"缺少字段：{missing[0]}。", field=missing[0]
                    )
                written = {part["key"] for part in input_spec.get("written", [])}
                for key in written.intersection(values):
                    if not isinstance(values[key], str) or len(values[key]) > 1000:
                        raise errs.invalid_input(f"{key} 需填写不超过 1000 字的文字。", field=key)
                extra = [key for key in values if key not in units and key not in written]
                if extra:
                    raise errs.invalid_input(
                        f"未知字段：{extra[0]}。", field=str(extra[0])
                    )
                for key, unit in units.items():
                    if not isinstance(values.get(key), str):
                        raise errs.invalid_input(
                            f"字段 {key} 必须是字符串。", field=key
                        )
                    if parse_quantity(values[key], unit) is None:
                        suffix = f"（{unit}）" if unit else ""
                        raise errs.invalid_input(
                            f"请检查 {key}{suffix}，可以填写数值或完整算式，例如 2*3*2。",
                            field=key,
                        )
                answer = json.dumps(values, ensure_ascii=False)
                resume: dict[str, Any] = {"type": "submit", "answer": answer}
                think_s = action.get("think_s")
                if isinstance(think_s, (int, float)) and not isinstance(think_s, bool):
                    resume["think_s"] = think_s
                return resume
            if prompt_kind == "short_text":
                text = input_obj.get("text")
                if not isinstance(text, str):
                    raise errs.invalid_input("短文本答案必须是字符串。", field="text")
                if not text.strip():
                    raise errs.invalid_input("答案不能为空。", field="text")
                resume = {"type": "submit", "answer": text}
                think_s = action.get("think_s")
                if isinstance(think_s, (int, float)) and not isinstance(think_s, bool):
                    resume["think_s"] = think_s
                return resume
            raise errs.invalid_input("暂不支持此题型。", field="kind")
        if action_type in ("hint", "continue", "retry", "skip"):
            return {"type": action_type}
        raise errs.action_not_allowed()

    # ------------------------------------------------------------ turn dispatch
    def _replay_handle(
        self, turn_id: str, action_id: str, session_id: int, event: dict[str, Any]
    ) -> TurnHandle:
        handle = TurnHandle(turn_id, action_id, session_id)
        handle.publish(event)
        handle.finish()
        return handle

    def dispatch_turn(
        self, student_id: int, lesson_id_raw: str, body: Any
    ) -> TurnHandle:
        with self._store() as initial_store:
            session = self._session_for_student(initial_store, student_id, lesson_id_raw)
            session_id = int(session["id"])
        if not isinstance(body, dict):
            raise errs.invalid_input("请求体必须是 JSON 对象。", field="action")
        action = body.get("action")
        if not isinstance(action, dict):
            raise errs.invalid_input("请求体缺少 action。", field="action")
        action_id = action.get("action_id")
        if not isinstance(action_id, str) or not action_id.strip():
            raise errs.invalid_input("缺少 action_id。", field="action_id")

        with self.state_lock:
            with self._store() as store:
                session = self._session_for_student(store, student_id, lesson_id_raw)
                session_id = int(session["id"])
                now = int(self.now_fn())
                if session_id in self.regrading:
                    raise errs.turn_in_progress()
                idem = store.bff.get_idempotency(session_id, action_id)
                settled = int(session.get("status", 1) or 0) in (3, 4)
                if idem is not None:
                    status = int(idem.get("status", 0) or 0)
                    if status == 1:
                        snap = self._build_snapshot_for_session(store, session, now)
                        seq = store.bff.allocate_event_seq(session_id)
                        event = {
                            "type": "turn_completed",
                            "turn_id": idem["turn_id"],
                            "seq": seq,
                            "at_ms": now,
                            "snapshot": snap,
                            "replayed": True,
                        }
                        return self._replay_handle(
                            str(idem["turn_id"]), action_id, session_id, event
                        )
                    if status == 0:
                        if settled and session_id not in self.active_turns:
                            # 过期/完成结算崩溃窗口：summary 已写 DB 但 turn 未提交
                            snap = self._recover_settled_turn(store, session, idem, now)
                            seq = store.bff.allocate_event_seq(session_id)
                            event = {
                                "type": "turn_completed",
                                "turn_id": idem["turn_id"],
                                "seq": seq,
                                "at_ms": now,
                                "snapshot": snap,
                                "replayed": True,
                            }
                            return self._replay_handle(
                                str(idem["turn_id"]), action_id, session_id, event
                            )
                        raise errs.turn_in_progress(retry_after_ms=400)
                    if status == 2:
                        if settled:
                            snap = self._recover_settled_turn(store, session, idem, now)
                            seq = store.bff.allocate_event_seq(session_id)
                            event = {
                                "type": "turn_completed",
                                "turn_id": idem["turn_id"],
                                "seq": seq,
                                "at_ms": now,
                                "snapshot": snap,
                                "replayed": True,
                            }
                            return self._replay_handle(
                                str(idem["turn_id"]), action_id, session_id, event
                            )
                        recovery = self._failed_commits.get((session_id, action_id))
                        if recovery is not None:
                            current_version = int(session.get("version", 0) or 0)
                            if current_version == int(recovery.get("old_version", -1)):
                                if (
                                    session_id in self.active_turns
                                    or store.bff.get_running_turn(session_id) is not None
                                ):
                                    raise errs.turn_in_progress(retry_after_ms=400)
                                recovered_snapshot = dict(recovery["snapshot"])
                                recovered_snapshot["server_time_ms"] = now
                                try:
                                    store.bff.commit_turn_success(
                                        tenant_id=int(session["tenant_id"]),
                                        lesson_session_id=session_id,
                                        action_id=action_id,
                                        turn_id=str(idem["turn_id"]),
                                        expected_version=int(recovery["old_version"]),
                                        new_version=int(recovery["new_version"]),
                                        entries=recovery["entries"],
                                        prompt_snapshot=recovery["prompt_snapshot"],
                                        snapshot_json=json.dumps(
                                            recovered_snapshot,
                                            ensure_ascii=False,
                                            separators=(",", ":"),
                                        ),
                                        now_ms=now,
                                    )
                                except Exception:
                                    pass
                                else:
                                    self._failed_commits.pop(
                                        (session_id, action_id), None
                                    )
                                    seq = store.bff.allocate_event_seq(session_id)
                                    event = {
                                        "type": "turn_completed",
                                        "turn_id": idem["turn_id"],
                                        "seq": seq,
                                        "at_ms": now,
                                        "snapshot": recovered_snapshot,
                                        "replayed": True,
                                    }
                                    return self._replay_handle(
                                        str(idem["turn_id"]), action_id, session_id, event
                                    )
                            else:
                                self._failed_commits.pop(
                                    (session_id, action_id), None
                                )
                        failed_expected = None
                        try:
                            payload = json.loads(idem.get("action_payload") or "{}")
                            if isinstance(payload, dict):
                                failed_expected = payload.get("expected_version")
                        except (TypeError, json.JSONDecodeError):
                            failed_expected = None
                        current_version = int(session.get("version", 0) or 0)
                        if (
                            isinstance(failed_expected, int)
                            and not isinstance(failed_expected, bool)
                            and current_version > failed_expected
                        ):
                            snap = self._build_snapshot_for_session(store, session, now)
                            store.bff.mark_idempotency_completed(
                                int(idem["id"]),
                                final_version=current_version,
                                result_snapshot=json.dumps(
                                    snap, ensure_ascii=False, separators=(",", ":")
                                ),
                                now_ms=now,
                            )
                            seq = store.bff.allocate_event_seq(session_id)
                            event = {
                                "type": "turn_completed",
                                "turn_id": idem["turn_id"],
                                "seq": seq,
                                "at_ms": now,
                                "snapshot": snap,
                                "replayed": True,
                            }
                            return self._replay_handle(
                                str(idem["turn_id"]), action_id, session_id, event
                            )
                if session_id in self.active_turns:
                    raise errs.turn_in_progress(retry_after_ms=400)
                running_row = store.bff.get_running_turn(session_id)
                if running_row is not None:
                    raise errs.turn_in_progress(retry_after_ms=400)

                reuse_failed = idem is not None and int(idem.get("status", 0) or 0) == 2
                turn_id = (
                    str(idem["turn_id"]) if reuse_failed and idem else new_turn_id()
                )
                handle = TurnHandle(turn_id, action_id, session_id)
                self.active_turns[session_id] = handle
                started = False
                try:
                    current_snapshot = self._build_snapshot_for_session(
                        store, session, now
                    )
                    expected = action.get("expected_version")
                    if isinstance(expected, bool) or not isinstance(expected, int):
                        raise errs.invalid_input(
                            "expected_version 必须是整数。", field="expected_version"
                        )
                    if expected != int(current_snapshot.get("version", 0)):
                        raise errs.version_conflict(current_snapshot)
                    self._validate_action_legal(action, current_snapshot, session, now)
                    resume = self._build_resume(action, current_snapshot)
                    payload_json = json.dumps(
                        action, ensure_ascii=False, separators=(",", ":")
                    )
                    if reuse_failed and idem is not None:
                        store.bff.set_idempotency_running(
                            int(idem["id"]), action_payload=payload_json, now_ms=now
                        )
                        row_id = int(idem["id"])
                    else:
                        row = store.bff.insert_idempotency_running(
                            tenant_id=int(session["tenant_id"]),
                            lesson_session_id=session_id,
                            action_id=action_id,
                            turn_id=turn_id,
                            action_payload=payload_json,
                            now_ms=now,
                        )
                        row_id = int(row["id"])
                    job = TurnJob(
                        lesson_session_id=session_id,
                        tenant_id=int(session["tenant_id"]),
                        student_id=int(student_id),
                        chapter_id=int(session["chapter_id"]),
                        turn_id=turn_id,
                        action_id=action_id,
                        action=action,
                        expected_version=int(expected),
                        resume=resume,
                        pre_prompt=current_snapshot.get("prompt"),
                        idempotency_row_id=row_id,
                    )
                    thread = threading.Thread(
                        target=self._run_turn_worker,
                        args=(handle, job),
                        daemon=True,
                        name=f"ait-turn-{session_id}",
                    )
                    thread.start()
                    started = True
                    return handle
                except BaseException:
                    if not started:
                        self.active_turns.pop(session_id, None)
                    raise

    # ------------------------------------------------------------ worker
    def _run_turn_worker(self, handle: TurnHandle, job: TurnJob) -> None:
        session_id = job.lesson_session_id
        execution: _TurnExecution | None = None
        try:
            with self._store() as store:
                session_row = store.repos.sessions.get(session_id)
                if session_row is None:
                    handle.finish()
                    return
                recorder = _RecordingGrader(self.grader)
                thread_id = (
                    f"{job.student_id}:{job.chapter_id}:{job.lesson_session_id}"
                )
                ctx = RunContext(
                    trace_id=f"tr_{job.turn_id}",
                    thread_id=thread_id,
                    lesson_session_id=session_id,
                    kp_id=None,
                    step="graph",
                    purpose="api_turn",
                )
                graph = self.graph_builder(
                    GraphDeps(
                        repos=store.repos,
                        ctx=ctx,
                        teacher=self.teacher,
                        grader=recorder,
                        planner=self.planner,
                        now_fn=self.now_fn,
                        checkpointer=self.checkpointer,
                    )
                )
                config = {"configurable": {"thread_id": thread_id}}
                try:
                    initial_state = dict(graph.get_state(config).values or {})
                except Exception:
                    initial_state = {}
                execution = _TurnExecution(
                    self, store, handle, job, session_row, recorder, initial_state
                )
                execution.emit(
                    "turn_started",
                    action_type=str(job.action.get("type") or ""),
                    expected_version=int(job.expected_version),
                )
                try:
                    if job.resume is None:
                        graph_input: Any = {
                            "tenant_id": job.tenant_id,
                            "student_id": job.student_id,
                            "chapter_id": job.chapter_id,
                        }
                    else:
                        graph_input = Command(resume=job.resume)
                    for mode, chunk in graph.stream(
                        graph_input,
                        config=config,
                        stream_mode=["custom", "updates"],
                    ):
                        if mode == "custom" and isinstance(chunk, dict):
                            chunk_type = chunk.get("type")
                            if chunk_type == "explain_chunk":
                                execution.on_explain_chunk(chunk)
                            elif chunk_type == "followup_chunk":
                                execution.on_followup_chunk(chunk)
                        elif mode == "updates" and isinstance(chunk, dict):
                            execution.handle_update_chunk(chunk)
                    execution.build_and_commit(graph, config)
                except Exception:
                    if not execution.committed:
                        execution.emit_failure()
                    elif not execution.terminal_emitted:
                        try:
                            fresh = store.repos.sessions.get(session_id) or session_row
                            snap = self._build_snapshot_for_session(store, fresh)
                            execution.emit("turn_completed", snapshot=snap)
                            execution.terminal_emitted = True
                        except Exception:
                            pass
        except Exception:
            if execution is None:
                # 连 graph 构建/初始化都失败：尽量落 failed + error + turn_completed
                try:
                    with self._store() as store:
                        try:
                            store.bff.mark_idempotency_failed(
                                job.idempotency_row_id, now_ms=int(self.now_fn())
                            )
                        except Exception:
                            pass
                        fresh = store.repos.sessions.get(session_id)
                        if fresh is not None:
                            snap = self._build_snapshot_for_session(store, fresh)
                        else:
                            snap = None
                        error = {
                            "code": "turn_failed",
                            "message": "老师那边暂时出了点问题，你的答案还在，可以直接重试。",
                            "retryable": True,
                        }
                        # 直接发布 error / turn_completed
                        for ev_type, fields in (
                            ("error", {"error": error}),
                            ("turn_completed", {"snapshot": snap}),
                        ):
                            try:
                                seq = store.bff.allocate_event_seq(session_id)
                                handle.publish(
                                    {
                                        "type": ev_type,
                                        "turn_id": job.turn_id,
                                        "seq": seq,
                                        "at_ms": int(self.now_fn()),
                                        **fields,
                                    }
                                )
                            except Exception:
                                pass
                except Exception:
                    pass
        finally:
            with self.state_lock:
                if self.active_turns.get(session_id) is handle:
                    self.active_turns.pop(session_id, None)
            handle.finish()

    # ------------------------------------------------------------ trace
    def read_trace(self, limit: int = 50) -> list[dict[str, Any]]:
        return read_trace_events(self.trace_path, limit)
