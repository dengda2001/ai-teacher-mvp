"""图状态 / DB / turn_log -> 前端视图模型（Prompt / Snapshot / Timeline / StreamHeader）。

这里不依赖 FastAPI；输入为 store（SqliteStore）与图 state/interrupt payload。
"""
from __future__ import annotations

import json
import re
import uuid
from typing import Any

from domain.enums import AnswerSource, EventName, ItemPurpose  # noqa: F401

from domain.multipart import public_spec
from .errors import ApiError

# ---------------------------------------------------------------------------
# 枚举 / ID 映射
# ---------------------------------------------------------------------------

VERDICT_BY_INT = {
    0: "incorrect",
    1: "correct",
    2: "needs_judge",
    3: "partial",
    4: "error",
    5: "not_graded",
}

VALID_VERDICTS = set(VERDICT_BY_INT.values())

KP_STATUS = {0: "pending", 1: "current", 2: "passed", 3: "abandoned"}
LESSON_STATUS = {0: "active", 1: "active", 2: "active", 3: "ended", 4: "expired"}
END_REASON = {0: "completed", 1: "timeout", 2: "user_exit", 3: "error"}

LOG_KIND_TO_ENTRY = {
    0: "explain",
    1: "followup",
    2: "example",
    3: "practice",
    4: "review",
    5: "summary",
}

ENTRY_KIND_TO_LOG = {v: k for k, v in LOG_KIND_TO_ENTRY.items()}
PROMPT_SNAPSHOT_KIND = 6

_UNSET = object()

STAGE_BY_LAST_NODE = {
    "explain_kp": "explain",
    "worked_example": "example",
    "practice": "practice",
    "review": "review",
    "grade": "practice",
    "review_feedback": "feedback",
}


def verdict_str(value: Any) -> str:
    if isinstance(value, str):
        return value if value in VALID_VERDICTS else "not_graded"
    try:
        return VERDICT_BY_INT.get(int(value), "not_graded")
    except (TypeError, ValueError):
        return "not_graded"


def kp_ext(kp_id: int | str | None) -> str | None:
    if kp_id is None:
        return None
    text = str(kp_id)
    if text.startswith("kp_"):
        return text
    return f"kp_{text}"


def kp_internal(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value)
    if text.startswith("kp_"):
        text = text[3:]
    try:
        return int(text)
    except ValueError:
        return None


def iv_ext(item_version_id: int | str | None) -> str | None:
    if item_version_id is None:
        return None
    text = str(item_version_id)
    if text.startswith("iv_"):
        return text
    return f"iv_{text}"


def iv_internal(value: Any) -> int | None:
    if value is None:
        return None
    text = str(value)
    if text.startswith("iv_"):
        text = text[3:]
    try:
        return int(text)
    except ValueError:
        return None


def lesson_ext(session_id: int | str) -> str:
    text = str(session_id)
    if text.startswith("les_"):
        return text
    return f"les_{text}"


def lesson_internal(value: Any) -> int | None:
    if not isinstance(value, str):
        return None
    text = value[4:] if value.startswith("les_") else value
    try:
        return int(text)
    except ValueError:
        return None


def new_prompt_id() -> str:
    return f"pr_{uuid.uuid4().hex[:12]}"


def new_entry_id() -> str:
    return f"tl_{uuid.uuid4().hex[:12]}"


def new_turn_id() -> str:
    return f"t_{uuid.uuid4().hex[:12]}"


# ---------------------------------------------------------------------------
# InputSpec / 字段映射
# ---------------------------------------------------------------------------

def parse_answer_spec(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def fields_from_spec(raw: Any) -> list[dict[str, Any]]:
    spec = parse_answer_spec(raw)
    fields = spec.get("fields") or spec.get("values") or []
    if not isinstance(fields, list):
        return []
    out: list[dict[str, Any]] = []
    for field in fields:
        if not isinstance(field, dict):
            continue
        key = field.get("key") or field.get("label")
        if key is None:
            continue
        item: dict[str, Any] = {
            "key": str(key),
            "label": str(field.get("label") or key),
        }
        if field.get("unit"):
            item["unit"] = str(field["unit"])
        if field.get("input_mode") in ("decimal", "integer"):
            item["input_mode"] = field["input_mode"]
        out.append(item)
    return out


def input_spec_from_fields(answer_type: Any, fields: Any, *, spec: Any = None) -> dict[str, Any]:
    try:
        answer_type_int = int(answer_type)
    except (TypeError, ValueError):
        answer_type_int = 3
    clean_fields: list[dict[str, Any]] = []
    if isinstance(fields, list):
        for field in fields:
            if not isinstance(field, dict):
                continue
            key = field.get("key") or field.get("label")
            if key is None:
                continue
            item: dict[str, Any] = {
                "key": str(key),
                "label": str(field.get("label") or key),
            }
            if field.get("unit"):
                item["unit"] = str(field["unit"])
            if field.get("input_mode") in ("decimal", "integer"):
                item["input_mode"] = field["input_mode"]
            clean_fields.append(item)
    if answer_type_int == 0:
        result = {"kind": "numeric", "fields": clean_fields}
        written = parse_answer_spec(spec).get("written")
        if written:
            result["written"] = [
                {"key": part["key"], "label": part["label"]} for part in written
            ]
        return result
    if answer_type_int == 1:
        return {"kind": "symbolic"}
    if answer_type_int == 2:
        return {
            "kind": "choice",
            "options": [
                {"id": f["key"], "label": f["label"]} for f in clean_fields
            ],
        }
    if answer_type_int == 4:
        return public_spec(spec)
    return {"kind": "short_text"}


def input_spec_from_item(item: dict[str, Any] | None) -> dict[str, Any]:
    if not item:
        return {"kind": "short_text"}
    return input_spec_from_fields(
        item.get("answer_type", 3), fields_from_spec(item.get("answer_spec")),
        spec=item.get("answer_spec"),
    )


def _segment_block_ids(segment: dict[str, Any] | None) -> set[int]:
    ids: set[int] = set()
    if isinstance(segment, dict):
        for value in segment.get("block_ids") or []:
            try:
                ids.add(int(value))
            except (TypeError, ValueError):
                continue
    return ids


def _normalize_match_text(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


_VISUAL_STOPWORDS = frozenset(
    {
        "figure", "shows", "shown", "with", "that", "this", "from", "into",
        "through", "across", "their", "where", "which", "when", "each",
        "equal", "steps", "gives", "rises", "origin", "curve", "graph",
        "graphs", "red", "line", "straight", "constant", "against",
    }
)


def _segment_match_text(context_pack: dict[str, Any], segment: dict[str, Any] | None) -> str:
    ids = _segment_block_ids(segment)
    parts: list[str] = []
    for block in context_pack.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        try:
            block_id = int(block.get("id"))
        except (TypeError, ValueError):
            continue
        if block_id in ids:
            parts.append(str(block.get("text") or ""))
    return " ".join(parts).lower()


def _stems(text: str, *, stopwords: frozenset[str] = frozenset()) -> set[str]:
    words = re.findall(r"[a-z]{4,}", text.lower())
    return {word[:5] for word in words if word not in stopwords}


def _equation_owner_index(
    context_pack: dict[str, Any],
    segments: list[dict[str, Any]],
    row: dict[str, Any],
) -> int:
    text = _normalize_match_text(
        row.get("plain") or row.get("body") or row.get("alt_text") or ""
    )
    if text:
        for index, segment in enumerate(segments):
            ids = _segment_block_ids(segment)
            for block in context_pack.get("blocks") or []:
                if not isinstance(block, dict):
                    continue
                try:
                    block_id = int(block.get("id"))
                except (TypeError, ValueError):
                    continue
                if block_id not in ids:
                    continue
                block_text = _normalize_match_text(block.get("text") or "")
                if block_text and (text in block_text or block_text in text):
                    return index
    return 0


def _visual_owner_index(
    context_pack: dict[str, Any],
    segments: list[dict[str, Any]],
    row: dict[str, Any],
) -> int:
    description = str(row.get("description") or "")
    # Drop figure captions like "Figure 23.1 ·" before keyword matching.
    description = re.sub(r"figure\s*\d+(\.\d+)*", " ", description, flags=re.I)
    tokens = _stems(description, stopwords=_VISUAL_STOPWORDS)
    if not tokens:
        return 0
    best_index = 0
    best_score = 0
    for index, segment in enumerate(segments):
        segment_stems = _stems(_segment_match_text(context_pack, segment))
        score = len(tokens & segment_stems)
        if score > best_score:
            best_index = index
            best_score = score
    return best_index


def _row_owner_index(
    context_pack: dict[str, Any],
    segments: list[dict[str, Any]],
    row: dict[str, Any],
    *,
    kind: str,
) -> int | None:
    block_id = row.get("block_id")
    if block_id is not None:
        try:
            wanted = int(block_id)
        except (TypeError, ValueError):
            wanted = None
        if wanted is not None:
            for index, segment in enumerate(segments):
                if wanted in _segment_block_ids(segment):
                    return index
            return None
    if kind == "equation":
        return _equation_owner_index(context_pack, segments, row)
    return _visual_owner_index(context_pack, segments, row)


def map_visuals(
    context_pack: dict[str, Any],
    segment: dict[str, Any] | None,
    *,
    segments: list[dict[str, Any]] | None = None,
    segment_index: int = 0,
) -> list[dict[str, Any]]:
    """当前讲解段的图示。

    KP 级图示（无 block_id）只归属一个讲解段，避免每一段重复显示同一张图：
    按描述关键词与各段 blocks 的匹配度选择归属段，无匹配时归属第一段。
    """
    segment_list = [
        item for item in (segments or []) if isinstance(item, dict)
    ]
    if not segment_list and isinstance(segment, dict) and segment:
        segment_list = [segment]
        segment_index = 0
    block_ids = _segment_block_ids(segment)

    def belongs(row: dict[str, Any]) -> bool:
        block_id = row.get("block_id")
        if block_id is None:
            if not segment_list:
                return segment_index == 0
            return (
                _row_owner_index(context_pack, segment_list, row, kind="visual")
                == segment_index
            )
        if not block_ids:
            return True
        try:
            return int(block_id) in block_ids
        except (TypeError, ValueError):
            return True

    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    for row in context_pack.get("visuals") or []:
        if not isinstance(row, dict) or not belongs(row):
            continue
        row_id = row.get("id")
        if row_id is not None:
            if int(row_id) in seen:
                continue
            seen.add(int(row_id))
        kind_int = int(row.get("kind", 0) or 0)
        if kind_int == 0:
            kind = "svg"
        elif kind_int == 1:
            kind = "html"
        else:
            continue
        path = str(row.get("path") or "")
        url = path if path.startswith(("http://", "https://", "/")) else f"/{path.lstrip('/')}"
        view: dict[str, Any] = {
            "id": f"v_{row_id}" if row_id is not None else f"v_{len(result) + 1}",
            "kind": kind,
            "url": url,
        }
        description = row.get("description")
        if description:
            view["description"] = str(description)
        result.append(view)
    return result


def map_equations(
    context_pack: dict[str, Any],
    segment: dict[str, Any] | None,
    *,
    segments: list[dict[str, Any]] | None = None,
    segment_index: int = 0,
) -> list[dict[str, Any]]:
    """当前讲解段的公式。

    KP 级公式（无 block_id）只归属一个讲解段：优先归属包含对应公式文本 block
    的那一段，找不到时归属第一段，避免每段重复展示同一个公式。
    """
    segment_list = [
        item for item in (segments or []) if isinstance(item, dict)
    ]
    if not segment_list and isinstance(segment, dict) and segment:
        segment_list = [segment]
        segment_index = 0
    block_ids = _segment_block_ids(segment)

    def belongs(row: dict[str, Any]) -> bool:
        block_id = row.get("block_id")
        if block_id is None:
            if not segment_list:
                return segment_index == 0
            return (
                _row_owner_index(context_pack, segment_list, row, kind="equation")
                == segment_index
            )
        if not block_ids:
            return True
        try:
            return int(block_id) in block_ids
        except (TypeError, ValueError):
            return True

    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    for row in context_pack.get("equations") or []:
        if not isinstance(row, dict) or not belongs(row):
            continue
        row_id = row.get("id")
        if row_id is not None:
            if int(row_id) in seen:
                continue
            seen.add(int(row_id))
        fmt_int = int(row.get("format", 0) or 0)
        format_name = "latex" if fmt_int == 1 else "plain"
        text = row.get("plain") or row.get("body") or row.get("alt_text") or ""
        if not str(text).strip():
            continue
        result.append({"text": str(text), "format": format_name})
    return result


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def _action(action_id: str, label: str, variant: str) -> dict[str, Any]:
    return {"id": action_id, "label": label, "variant": variant}


def _actions_from_options(
    options: Any, labels: dict[str, tuple[str, str]]
) -> list[dict[str, Any]]:
    if not isinstance(options, list):
        options = list(labels.keys())
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for opt in options:
        if not isinstance(opt, str) or opt in seen:
            continue
        if opt in labels:
            label, variant = labels[opt]
            out.append(_action(opt, label, variant))
            seen.add(opt)
    return out


# ---------------------------------------------------------------------------
# SnapshotBuilder
# ---------------------------------------------------------------------------

def lesson_offer(bff: Any, student_id: int, chapter_id: int, *,
                 ignore_session_id: int | None = None) -> dict[str, Any]:
    decision = bff.lesson_eligibility(student_id, chapter_id, ignore_session_id=ignore_session_id)
    kind = decision["kind"]
    cost = 0
    if kind in ("normal", "remedial"):
        product = bff.get_product("single_40min")
        if not product or product["status"] != 0:
            kind = "unavailable"
        else:
            cost = int(product["credit_cost"])
    return {"kind": kind, "targets": decision["targets"], "credit_cost": cost}


class SnapshotBuilder:
    def __init__(self, store: Any, session: dict[str, Any], now_ms: int) -> None:
        self.store = store
        self.bff = store.bff
        self.session = session
        self.session_id = int(session["id"])
        self.student_id = int(session["student_id"])
        self.tenant_id = int(session["tenant_id"])
        self.chapter_id = int(session["chapter_id"])
        self.now_ms = int(now_ms)
        self.chapter = self.bff.get_chapter(self.chapter_id) or {}
        subject = store.repos.content.subject(self.chapter_id) or {}
        self.subject = subject

    def summary_next(self) -> dict[str, Any] | None:
        offer = lesson_offer(self.bff, self.student_id, self.chapter_id,
                             ignore_session_id=self.session_id)
        if offer["kind"] == "completed":
            return {"kind": "chapter_complete", "label": "本章已完成"}
        labels = {"normal": "开始下一节", "remedial": "开始专项巩固", "resume": "继续学习"}
        if offer["kind"] not in labels:
            return None
        return {**offer, "kind": "next_lesson" if offer["kind"] == "normal" else offer["kind"],
                "label": labels[offer["kind"]]}

    # ------------------------------------------------------------ 基础查询
    def item_row(self, item_version_id: Any) -> dict[str, Any] | None:
        value = iv_internal(item_version_id)
        if value is None:
            try:
                value = int(item_version_id)
            except (TypeError, ValueError):
                return None
        try:
            return self.store.repos.items.by_version_id(value)
        except Exception:
            return None

    def kp_row(self, kp_id: Any) -> dict[str, Any] | None:
        value = kp_internal(kp_id)
        if value is None:
            return None
        try:
            return self.store.repos.content.kp(value)
        except Exception:
            return None

    def _kp_info(self, state: dict[str, Any], qid: Any = None) -> tuple[str | None, str | None]:
        internal: int | None = None
        if qid is not None:
            item = self.item_row(qid)
            if item and item.get("knowledge_point_id") is not None:
                internal = int(item["knowledge_point_id"])
        if internal is None:
            internal = kp_internal(state.get("kp_id"))
        if internal is None:
            context_pack = state.get("context_pack") or {}
            kp = context_pack.get("kp") if isinstance(context_pack, dict) else None
            if isinstance(kp, dict) and kp.get("id") is not None:
                internal = int(kp["id"])
        if internal is None:
            return None, None
        title = None
        context_pack = state.get("context_pack") or {}
        kp = context_pack.get("kp") if isinstance(context_pack, dict) else None
        if isinstance(kp, dict) and kp.get("id") is not None and int(kp["id"]) == internal:
            title = kp.get("title")
        if not title:
            kp_row = self.kp_row(internal)
            title = kp_row.get("title") if kp_row else None
        return kp_ext(internal), str(title) if title else None

    # ------------------------------------------------------------ timeline
    def timeline_from_logs(self, logs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for row in logs:
            kind = int(row["kind"])
            if kind == PROMPT_SNAPSHOT_KIND:
                continue
            try:
                payload = json.loads(row["payload"])
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict):
                continue
            clean = {k: v for k, v in payload.items() if not str(k).startswith("_")}
            clean["id"] = row.get("entry_id") or clean.get("id")
            clean["kind"] = LOG_KIND_TO_ENTRY.get(kind, clean.get("kind"))
            clean["at_ms"] = int(row["at_ms"])
            if clean.get("kind") in ("practice", "review"):
                clean.pop("item_version_id", None)
            if kind == 0:
                clean.pop("index", None)
                clean.pop("total", None)
            if kind == 1:
                clean.pop("last_node", None)
            entries.append(clean)
        return entries

    def latest_prompt_from_logs(
        self, logs: list[dict[str, Any]]
    ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        for row in reversed(logs):
            if int(row["kind"]) != PROMPT_SNAPSHOT_KIND:
                continue
            try:
                payload = json.loads(row["payload"])
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict):
                continue
            meta = payload.get("_meta") if isinstance(payload.get("_meta"), dict) else {}
            prompt = {k: v for k, v in payload.items() if not str(k).startswith("_")}
            return prompt, meta
        return None, {}

    # ------------------------------------------------------------ 进度 / 课次
    def build_progress(self) -> dict[str, Any]:
        rows = self.bff.list_kp_progress(self.student_id, self.chapter_id)
        evidence = self.bff.correct_evidence(self.student_id, self.chapter_id)
        kps: list[dict[str, Any]] = []
        current_kp_id: str | None = None
        for index, row in enumerate(rows):
            status = KP_STATUS.get(int(row.get("status", 0) or 0), "pending")
            ext = kp_ext(row["kp_id"])
            if status == "current":
                current_kp_id = ext
            kps.append(
                {
                    "id": ext,
                    "correct_by_support": evidence.get(row["kp_id"], {}),
                    "ordinal": index + 1,
                    "title": row.get("kp_title") or "",
                    "status": status,
                    "mastery": round(float(row.get("level") or 0.0), 4),
                    "threshold": float(row.get("kp_threshold") or 0.0),
                    "evidence_n": int(row.get("evidence_n") or 0),
                    "assessment_mode": (
                        "explanation_only"
                        if int(row.get("kp_assessment_mode") or 0) == 1
                        else "evidence"
                    ),
                }
            )
        chapter_progress = self.store.repos.progress.chapter_progress(
            self.student_id, self.chapter_id
        )
        chapter_complete = bool(
            chapter_progress
            and int(chapter_progress.get("status", 0) or 0) == 2
        )
        if not chapter_complete and kps:
            chapter_complete = all(k["status"] == "passed" for k in kps)
        return {
            "kps": kps,
            "current_kp_id": current_kp_id,
            "chapter_complete": chapter_complete,
        }

    def build_lesson(self) -> dict[str, Any]:
        session = self.session
        status = LESSON_STATUS.get(int(session.get("status", 1) or 0), "active")
        started = session.get("started_at")
        if started is None:
            started = session.get("created_at") or self.now_ms
        ends = session.get("ends_at")
        if ends is None:
            budget = int(session.get("time_budget_s") or 0)
            ends = int(started) + budget * 1000
        lesson: dict[str, Any] = {
            "started_at_ms": int(started),
            "ends_at_ms": int(ends),
            "status": status,
        }
        if status == "ended" and session.get("ended_reason") is not None:
            lesson["ended_reason"] = END_REASON.get(
                int(session["ended_reason"]), "completed"
            )
        return lesson

    def build_deadlines(
        self, prompt: dict[str, Any] | None, prompt_meta: dict[str, Any] | None
    ) -> list[dict[str, Any]]:
        deadlines: list[dict[str, Any]] = []
        session = self.session
        if session.get("ends_at") is not None:
            deadlines.append({"kind": "lesson", "at_ms": int(session["ends_at"])})
        elif session.get("started_at") is not None:
            ends = int(session["started_at"]) + int(session.get("time_budget_s") or 0) * 1000
            deadlines.append({"kind": "lesson", "at_ms": ends})
        if prompt_is_review(prompt):
            meta = prompt_meta or {}
            review_deadline = meta.get("review_deadline_ms")
            if review_deadline is None and isinstance(prompt, dict):
                if prompt.get("kind") == "question" and isinstance(prompt.get("deadline"), dict):
                    review_deadline = prompt["deadline"].get("at_ms")
            if review_deadline:
                deadlines.append({"kind": "review", "at_ms": int(review_deadline)})
        return deadlines

    # ------------------------------------------------------------ Snapshot
    def build_snapshot(
        self,
        *,
        prompt: Any = _UNSET,
        prompt_meta: dict[str, Any] | None = None,
        version: int | None = None,
        extra_timeline: list[dict[str, Any]] | None = None,
        logs: list[dict[str, Any]] | None = None,
        in_progress_turn_id: str | None = None,
        server_time_ms: int | None = None,
    ) -> dict[str, Any]:
        log_rows = self.bff.list_turn_log(self.session_id) if logs is None else logs
        timeline = self.timeline_from_logs(log_rows)
        if extra_timeline:
            known = {entry.get("id") for entry in timeline}
            for entry in extra_timeline:
                clean = {k: v for k, v in entry.items() if not str(k).startswith("_")}
                if clean.get("id") in known:
                    continue
                timeline.append(clean)
        if prompt is _UNSET:
            prompt_obj, latest_meta = self.latest_prompt_from_logs(log_rows)
            # Keep historical summary text, but refresh actions after another lesson opens.
            if prompt_obj and prompt_obj.get("kind") == "summary":
                prompt_obj["next"] = self.summary_next()
            if prompt_meta is None:
                prompt_meta = latest_meta
        else:
            prompt_obj = prompt
        frozen = (prompt_meta or {}).get("progress")
        progress = frozen if isinstance(frozen, dict) else self.build_progress()
        lesson = self.build_lesson()
        status = lesson["status"]
        chapter = self.chapter or {}
        subject_name = self.subject.get("name") if isinstance(self.subject, dict) else None
        chapter_view: dict[str, Any] = {
            "id": chapter.get("code") or str(self.chapter_id),
            "title": chapter.get("title") or "",
        }
        if subject_name:
            chapter_view["subject"] = subject_name
        return {
            "lesson_id": lesson_ext(self.session_id),
            "status": status,
            "version": int(self.session["version"]) if version is None else int(version),
            "server_time_ms": int(server_time_ms if server_time_ms is not None else self.now_ms),
            "chapter": chapter_view,
            "lesson": lesson,
            "progress": progress,
            "prompt": prompt_obj,
            "timeline": timeline,
            "deadlines": self.build_deadlines(prompt_obj, prompt_meta),
            "in_progress_turn_id": in_progress_turn_id,
        }

    # ------------------------------------------------------------ 提示历史
    def gather_hints(
        self,
        question_ext: str | None,
        attempt_current: int,
        logs: list[dict[str, Any]],
        extra: tuple[int, str | None] | None = None,
    ) -> list[dict[str, Any]]:
        found: dict[int, str] = {}
        if question_ext:
            for row in logs:
                if int(row["kind"]) != PROMPT_SNAPSHOT_KIND:
                    continue
                try:
                    payload = json.loads(row["payload"])
                except (TypeError, json.JSONDecodeError):
                    continue
                if not isinstance(payload, dict):
                    continue
                if payload.get("kind") != "question" or payload.get("stage") != "practice":
                    continue
                if payload.get("question_id") != question_ext:
                    continue
                attempt = payload.get("attempt") or {}
                try:
                    prior_attempt = int(attempt.get("current", 1) or 1)
                except (TypeError, ValueError):
                    prior_attempt = 1
                if prior_attempt != int(attempt_current):
                    continue
                hints = payload.get("hints")
                if isinstance(hints, list):
                    for hint in hints:
                        if isinstance(hint, dict) and hint.get("level") is not None:
                            try:
                                found[int(hint["level"])] = str(hint.get("text") or "")
                            except (TypeError, ValueError):
                                pass
                hint = payload.get("hint")
                if isinstance(hint, dict) and hint.get("level") is not None:
                    try:
                        found[int(hint["level"])] = str(hint.get("text") or "")
                    except (TypeError, ValueError):
                        pass
        if extra is not None:
            level, text = extra
            if int(level or 0) > 0 and text:
                found[int(level)] = str(text)
        return [
            {"level": level, "text": found[level]}
            for level in sorted(found)
        ]

    # ------------------------------------------------------------ Prompt
    def build_prompt(
        self,
        interrupt_payload: dict[str, Any],
        state: dict[str, Any],
        logs: list[dict[str, Any]],
        *,
        detail_override: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """返回 (prompt, meta)；meta 记录 review_deadline_ms 等内部信息。"""
        kind = interrupt_payload.get("type") if isinstance(interrupt_payload, dict) else None
        if kind == "review_question":
            return self._build_question_prompt(interrupt_payload, state, logs)
        if kind == "example_question":
            return self._build_question_prompt(interrupt_payload, state, logs)
        if kind == "practice_question":
            return self._build_question_prompt(interrupt_payload, state, logs)
        if kind == "student_turn":
            last_node = interrupt_payload.get("last_node")
            if last_node == "review_feedback":
                return self._build_review_feedback_prompt(
                    interrupt_payload, state, logs
                )
            if last_node == "grade":
                return self._build_practice_feedback_prompt(
                    interrupt_payload, state, logs, detail_override=detail_override
                )
            return self._build_continue_prompt(interrupt_payload, state)
        # 兜底：未知 interrupt -> 继续 prompt（前端可展示占位）
        return self._build_continue_prompt(
            {"type": "student_turn", "last_node": "explain_kp", "options": ["continue", "question"]},
            state,
        )

    def _build_question_prompt(
        self,
        payload: dict[str, Any],
        state: dict[str, Any],
        logs: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        payload_type = payload.get("type")
        stage = {
            "review_question": "review",
            "example_question": "example",
            "practice_question": "practice",
        }.get(str(payload_type), "practice")
        qid = payload.get("q_id")
        item = self.item_row(qid)
        stem = payload.get("stem")
        if stem is None and item:
            stem = item.get("stem")
        stem = str(stem or "")
        fields = payload.get("fields")
        if not fields and item:
            fields = fields_from_spec(item.get("answer_spec"))
        answer_type = payload.get("answer_type")
        if answer_type is None and item:
            answer_type = item.get("answer_type", 3)
        input_spec = input_spec_from_fields(answer_type, fields, spec=(item or {}).get("answer_spec"))
        kp_ext_id, kp_title = self._kp_info(state, qid)
        question_id = iv_ext(qid)
        prompt: dict[str, Any] = {
            "kind": "question",
            "prompt_id": new_prompt_id(),
            "stage": stage,
            "question_id": question_id,
            "kp_id": kp_ext_id,
        }
        if kp_title:
            prompt["kp_title"] = kp_title
        prompt["stem"] = stem
        prompt["input"] = input_spec
        meta: dict[str, Any] = {}
        if stage == "review":
            try:
                index = int(payload.get("index", 0) or 0) + 1
            except (TypeError, ValueError):
                index = 1
            try:
                total = int(payload.get("total", 1) or 1)
            except (TypeError, ValueError):
                total = 1
            prompt["progress"] = {"index": index, "total": total}
            prompt["hint"] = None
            deadline_ms = 0
            try:
                deadline_ms = int(payload.get("deadline_ms") or 0)
            except (TypeError, ValueError):
                deadline_ms = 0
            if not deadline_ms:
                try:
                    deadline_ms = int(state.get("review_deadline_ms") or 0)
                except (TypeError, ValueError):
                    deadline_ms = 0
            if deadline_ms:
                prompt["deadline"] = {"kind": "review", "at_ms": deadline_ms}
                meta["review_deadline_ms"] = deadline_ms
            prompt["actions"] = [
                _action("submit", "提交答案", "primary"),
                _action("question", "问老师", "ghost"),
            ]
        elif stage == "example":
            prompt["hint"] = None
            prompt["actions"] = [
                _action("submit", "提交自检", "primary"),
                _action("skip", "看解答", "secondary"),
                _action("check_step", "检查一步", "secondary"),
                _action("question", "问老师", "ghost"),
            ]
        else:
            try:
                index = int(payload.get("index", 1) or 1)
            except (TypeError, ValueError):
                index = 1
            try:
                total = int(payload.get("total", 1) or 1)
            except (TypeError, ValueError):
                total = 1
            prompt["progress"] = {"index": index, "total": total}
            try:
                hint_level = int(payload.get("hint_level") or state.get("hint_level") or 0)
            except (TypeError, ValueError):
                hint_level = 0
            hint_text = payload.get("hint")
            if hint_text is None:
                hint_text = state.get("hint_text")
            try:
                attempt_current = int(state.get("answer_attempt") or 1)
            except (TypeError, ValueError):
                attempt_current = 1
            hint = (
                {"level": hint_level, "text": str(hint_text)}
                if hint_level > 0 and hint_text
                else None
            )
            hints = self.gather_hints(
                question_id,
                attempt_current,
                logs,
                extra=(hint_level, hint_text) if hint else None,
            )
            prompt["hint"] = hint
            prompt["hints"] = hints
            prompt["attempt"] = {"current": attempt_current, "max": 2}
            hint_label = "再给一点提示" if hint else "给点提示"
            prompt["actions"] = [
                _action("submit", "提交答案", "primary"),
                _action("hint", hint_label, "secondary"),
                _action("check_step", "检查一步", "secondary"),
                _action("question", "问老师", "ghost"),
            ]
        return prompt, meta

    def _build_continue_prompt(
        self, payload: dict[str, Any], state: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        kp_ext_id, kp_title = self._kp_info(state)
        segments = state.get("explain_segments") or []
        try:
            index = int(state.get("explain_index", 0) or 0)
        except (TypeError, ValueError):
            index = 0
        more_segments = index + 1 < len(segments)
        if more_segments:
            label = "继续下一段"
        else:
            kp_id_int = kp_internal(state.get("kp_id"))
            context_pack = state.get("context_pack") or {}
            examples = context_pack.get("examples") if isinstance(context_pack, dict) else None
            practice_items = (
                context_pack.get("practice_items")
                if isinstance(context_pack, dict)
                else None
            )
            has_example = bool(examples)
            if kp_id_int is not None and not has_example:
                try:
                    has_example = self.store.repos.items.example_for_kp(kp_id_int) is not None
                except Exception:
                    has_example = False
            if has_example:
                label = "进入例题"
            elif practice_items:
                label = "进入练习"
            else:
                kp_row = self.kp_row(kp_id_int)
                if kp_row is not None and int(kp_row.get("assessment_mode", 0) or 0) == 1:
                    label = "继续学习"
                else:
                    label = "继续学习"
        options = payload.get("options") or ["continue", "question"]
        # Explain-stage ContinuePrompt always offers stage helpers in server order:
        # continue(primary) -> rephrase(secondary) -> skip(secondary) -> question(ghost).
        explain_options = list(options)
        for helper in ("rephrase", "skip"):
            if helper not in explain_options:
                explain_options.append(helper)
        ordered = [
            opt
            for opt in ("continue", "rephrase", "skip", "question")
            if opt in explain_options
        ]
        actions = _actions_from_options(
            ordered,
            {
                "continue": (label, "primary"),
                "rephrase": ("换种讲法", "secondary"),
                "skip": ("我想自己试", "secondary"),
                "question": ("问老师", "ghost"),
            },
        )
        prompt: dict[str, Any] = {
            "kind": "continue",
            "prompt_id": new_prompt_id(),
            "stage": "explain",
            "kp_id": kp_ext_id,
        }
        if kp_title:
            prompt["kp_title"] = kp_title
        prompt["label"] = label
        prompt["actions"] = actions
        return prompt, {}

    def _kp_progress_row(self, state: dict[str, Any]) -> dict[str, Any] | None:
        kp_id_int = kp_internal(state.get("kp_id"))
        if kp_id_int is None:
            return None
        try:
            return self.store.repos.progress.get(self.student_id, kp_id_int)
        except Exception:
            return None

    def _kp_mastery(self, state: dict[str, Any]) -> dict[str, Any] | None:
        kp_id_int = kp_internal(state.get("kp_id"))
        if kp_id_int is None:
            return None
        row = self._kp_progress_row(state)
        kp_row = self.kp_row(kp_id_int)
        if row is None:
            return None
        return {
            "level": round(float(row.get("level") or 0.0), 4),
            "threshold": float(
                (kp_row or {}).get("threshold", state.get("threshold", 0.0))
            ),
            "evidence_n": int(row.get("evidence_n") or 0),
        }

    def _practice_feedback_guidance(
        self,
        verdict: str,
        prompt: dict[str, Any],
        state: dict[str, Any],
    ) -> tuple[list[str], str]:
        """确定性生成学生可读反馈（不暴露阈值/证据次数等数值或术语）。"""
        action_ids = [
            a.get("id")
            for a in prompt.get("actions") or []
            if isinstance(a, dict)
        ]
        support = prompt.get("support")
        mastery = prompt.get("mastery") or {}
        progress = self._kp_progress_row(state) or {}
        known: list[str] = []
        if verdict == "correct":
            known.append(
                {
                    "independent": "这道题你独立答对了。",
                    "hint": "你在提示的帮助下答对了，说明方法已经会了。",
                    "question": "你提问后自己答对了。",
                    "repeat": "这次重做你答对了。",
                    "unknown": "这道题你答对了，做得不错。",
                }.get(str(support) if support else "unknown", "这道题你答对了，做得不错。")
            )
            try:
                level = float(mastery.get("level") or 0.0)
                threshold = float(mastery.get("threshold") or 0.0)
            except (TypeError, ValueError):
                level = 0.0
                threshold = 0.0
            if threshold > 0 and level >= threshold:
                known.append("这个知识点已经达到通过标准。")
            if "continue" in action_ids:
                next_step = "点「继续」进入下一步。"
            else:
                next_step = "看看上面的反馈，再选择下一步操作。"
        elif verdict in ("incorrect", "partial"):
            known.append("这次作答已经保存，不会扣掉你之前的正确记录。")
            try:
                correct_n = int(progress.get("correct_n") or 0)
            except (TypeError, ValueError):
                correct_n = 0
            if correct_n > 0:
                known.append("这个知识点你已经有过答对记录。")
            if "retry" in action_ids:
                next_step = (
                    "先看上面的反馈，改好后点「再试一次」；"
                    "也可以点「检查一步」或「问老师」。"
                )
            else:
                next_step = "先看反馈确认哪一步出错，再点「继续」；也可以「问老师」。"
        else:
            known.append("这次作答已经保存，不计分也不算答错。")
            if "retry" in action_ids:
                next_step = "点「再试一次」重新判分。"
            else:
                next_step = "点「继续」，老师之后会复核。"
        return known, next_step

    def _build_practice_feedback_prompt(
        self,
        payload: dict[str, Any],
        state: dict[str, Any],
        logs: list[dict[str, Any]],
        *,
        detail_override: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        qid = state.get("current_item_version_id")
        lv = state.get("last_verdict") or {}
        prompt: dict[str, Any] = {
            "kind": "feedback",
            "prompt_id": new_prompt_id(),
            "stage": "practice",
            "question_id": iv_ext(qid),
            "verdict": verdict_str(lv.get("verdict")),
        }
        detail = detail_override
        if not detail and qid is not None:
            q_ext = iv_ext(qid)
            for row in reversed(logs):
                if int(row["kind"]) != ENTRY_KIND_TO_LOG["practice"]:
                    continue
                try:
                    logged = json.loads(row["payload"])
                except (TypeError, json.JSONDecodeError):
                    continue
                if isinstance(logged, dict) and logged.get("question_id") == q_ext:
                    candidate = logged.get("detail")
                    if candidate and str(candidate).strip():
                        detail = str(candidate)
                        break
        if detail:
            prompt["detail"] = str(detail)
        prompt["feedback"] = str(state.get("last_feedback") or "")
        if lv.get("support"):
            prompt["support"] = lv["support"]
        diagnosis = lv.get("diagnosis") or {}
        if diagnosis.get("status") == "candidate" and diagnosis.get("question"):
            prompt["clarification"] = diagnosis["question"]
        mastery = self._kp_mastery(state)
        if mastery is not None:
            prompt["mastery"] = mastery
        options = payload.get("options") or ["continue", "question"]
        actions: list[dict[str, Any]] = []
        if "continue" in options:
            actions.append(_action("continue", "继续", "primary"))
        if "retry" in options:
            actions.append(_action("retry", "再试一次", "secondary"))
        if "question" in options:
            actions.append(_action("question", "问老师", "ghost"))
        prompt["actions"] = actions
        known, next_step = self._practice_feedback_guidance(
            str(prompt.get("verdict") or "not_graded"), prompt, state
        )
        if known:
            prompt["known"] = known
        if next_step:
            prompt["next_step"] = next_step
        return prompt, {}

    def _build_review_feedback_prompt(
        self,
        payload: dict[str, Any],
        state: dict[str, Any],
        logs: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        rr = state.get("review_result") or {}
        qid = rr.get("item_version_id")
        if qid is None:
            qid = state.get("current_item_version_id")
        prompt: dict[str, Any] = {
            "kind": "feedback",
            "prompt_id": new_prompt_id(),
            "stage": "review",
            "question_id": iv_ext(qid),
            "verdict": verdict_str(
                rr.get("verdict", (state.get("last_verdict") or {}).get("verdict"))
            ),
        }
        detail = rr.get("detail")
        if detail:
            prompt["detail"] = str(detail)
        prompt["feedback"] = str(
            rr.get("feedback") or state.get("last_feedback") or ""
        )
        try:
            index = int(rr.get("index", 0) or 0) + 1
        except (TypeError, ValueError):
            index = 1
        try:
            total = int(rr.get("total", 1) or 1)
        except (TypeError, ValueError):
            total = 1
        prompt["progress"] = {"index": index, "total": total}
        has_more = bool(rr.get("has_more"))
        prompt["actions"] = [
            _action("continue", "继续下一题" if has_more else "继续", "primary"),
            _action("question", "问老师", "ghost"),
        ]
        prompt["known"] = ["这道复习题不计入本章的掌握记录。"]
        prompt["next_step"] = (
            "点「继续下一题」。" if has_more else "点「继续」回到讲解/学习。"
        )
        meta: dict[str, Any] = {}
        try:
            deadline_ms = int(state.get("review_deadline_ms") or 0)
        except (TypeError, ValueError):
            deadline_ms = 0
        if deadline_ms:
            meta["review_deadline_ms"] = deadline_ms
        return prompt, meta

    # ------------------------------------------------------------ Summary
    def build_summary(
        self,
        state: dict[str, Any],
        summary_message: str | None,
        logs: list[dict[str, Any]],
        *,
        entry_id: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        structured: dict[str, Any] | None = None
        try:
            memories = self.store.repos.memory.list(
                self.student_id, kind=3
            )
            for row in memories:
                if row.get("memory_key") == f"lesson_summary:{self.session_id}":
                    raw = row.get("structured")
                    if isinstance(raw, str):
                        try:
                            parsed = json.loads(raw)
                        except json.JSONDecodeError:
                            parsed = None
                    else:
                        parsed = raw
                    if isinstance(parsed, dict):
                        structured = parsed
                    break
        except Exception:
            structured = None

        def _ints(values: Any) -> list[int]:
            result: list[int] = []
            for value in values or []:
                if isinstance(value, dict):
                    value = value.get("kp_id")
                try:
                    number = int(value)
                except (TypeError, ValueError):
                    continue
                if number not in result:
                    result.append(number)
            return result

        # Memory writes are best effort. The settlement event holds the same snapshot.
        if structured is None:
            for event in self.store.repos.events.list_for_lesson(self.student_id, self.session_id):
                if event["name"] not in (EventName.LESSON_COMPLETED, EventName.LESSON_TIMEOUT):
                    continue
                try:
                    parsed = json.loads(event["props"])
                except (TypeError, ValueError):
                    continue
                if isinstance(parsed, dict):
                    structured = parsed
                    break

        data = structured or {}
        weak_internal = _ints(data.get("weak_kp_ids"))
        covered_internal = _ints(data.get("covered_kp_ids"))
        fields: dict[str, Any] = {
            "covered_kp_ids": [kp_ext(value) for value in covered_internal],
            "weak_kp_ids": [kp_ext(value) for value in weak_internal],
        }
        for key in ("mastered_kp_ids", "explained_kp_ids", "unverified_kp_ids"):
            if isinstance(data.get(key), list):
                fields[key] = [kp_ext(value) for value in _ints(data[key])]
        chapter_progress = data.get("chapter_progress")
        if isinstance(chapter_progress, dict) and {"mastered", "total"} <= chapter_progress.keys():
            fields["chapter_progress"] = chapter_progress
        chapter_complete = bool(data.get("chapter_complete", state.get("chapter_complete")))
        text = str(summary_message or "").strip()
        if not text:
            text = "本节课已结束。"
            if "covered_kp_ids" in data:
                text = f"本节覆盖 {len(covered_internal)} 个知识点，需复习 {len(weak_internal)} 个。"
            if "mastered_kp_ids" in fields and "unverified_kp_ids" in fields:
                text += f"已掌握 {len(fields['mastered_kp_ids'])} 个，待验证 {len(fields['unverified_kp_ids'])} 个。"
            if fields.get("explained_kp_ids"):
                text += f"已讲解 {len(fields['explained_kp_ids'])} 个无练习知识点。"
            if "chapter_progress" in fields:
                text += f"本章累计掌握 {chapter_progress['mastered']}/{chapter_progress['total']} 个知识点。"
        legacy_list = "需要复习的 KP：" + ", ".join(str(value) for value in weak_internal) + "。"
        if weak_internal and legacy_list in text:
            titles = [str((self.kp_row(kp) or {}).get("title") or kp_ext(kp)) for kp in weak_internal]
            text = text.replace(legacy_list, f"需要复习的 KP：{'、'.join(titles)}。")
        prompt: dict[str, Any] = {
            "kind": "summary",
            "prompt_id": new_prompt_id(),
            "lesson_status": "ended",
            "chapter_complete": chapter_complete,
            "text": text,
            **fields,
            "next": self.summary_next(),
            "actions": [],
        }
        entry: dict[str, Any] = {
            "id": entry_id or new_entry_id(),
            "at_ms": self.now_ms,
            "kind": "summary",
            "text": text,
            "chapter_complete": chapter_complete,
            **fields,
        }
        return prompt, entry


def prompt_is_review(prompt: dict[str, Any] | None) -> bool:
    if not isinstance(prompt, dict):
        return False
    kind = prompt.get("kind")
    if kind == "question":
        return prompt.get("stage") == "review"
    if kind == "feedback":
        return prompt.get("stage") == "review"
    return False


def prompt_actions(prompt: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(prompt, dict):
        return []
    actions = prompt.get("actions")
    return actions if isinstance(actions, list) else []


def prompt_action_ids(prompt: dict[str, Any] | None) -> list[str]:
    ids: list[str] = []
    for action in prompt_actions(prompt):
        if isinstance(action, dict) and isinstance(action.get("id"), str):
            ids.append(action["id"])
    return ids


def sanitize_entry_payload(entry: dict[str, Any]) -> dict[str, Any]:
    """落 turn_log 的 payload：去掉内部字段。"""
    return {k: v for k, v in entry.items() if not str(k).startswith("_")}


__all__ = [
    "SnapshotBuilder",
    "ApiError",
    "verdict_str",
    "kp_ext",
    "kp_internal",
    "iv_ext",
    "iv_internal",
    "lesson_ext",
    "lesson_internal",
    "new_prompt_id",
    "new_entry_id",
    "new_turn_id",
    "prompt_is_review",
    "prompt_actions",
    "prompt_action_ids",
    "sanitize_entry_payload",
    "input_spec_from_fields",
    "input_spec_from_item",
    "fields_from_spec",
    "map_visuals",
    "map_equations",
    "STAGE_BY_LAST_NODE",
    "ENTRY_KIND_TO_LOG",
    "PROMPT_SNAPSHOT_KIND",
]
