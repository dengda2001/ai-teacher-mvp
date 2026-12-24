"""教学图节点签名。

边界：
- 这里只定义签名 + 中文 docstring；**内部逻辑由 dd 在 T2 实现**。
- 每个 `raise NotImplementedError` 都指向 `docs/graph-handoff.md` 的对应节点。
- 节点通过 `Repos` 读写 DB；不直接 import SQLite/FastAPI/LangGraph。
"""
from __future__ import annotations

import hashlib
import inspect
import json
import time
from typing import Any

from domain.lesson_cycles import MAX_CYCLES, ROUND_SIZE
from domain.enums import (
    AnswerSource,
    AssessmentMode,
    ChapterStatus,
    EventName,
    ItemPurpose,
    KPStatus,
    LessonEndReason,
    LessonStatus,
    MemoryKind,
    MemorySource,
    MemoryStatus,
    Verdict,
)
from domain.practice_evidence import first_attempt_projection, practice_support
from domain.repositories import Repos
from langchain_core.messages import AIMessage
from langgraph.config import get_stream_writer
from langgraph.types import Command, interrupt

from .contracts import (
    Explanation,
    GradeResult,
    Grader,
    Planner,
    RunContext,
    Teacher,
)
from .events import EventType, get_event_type
from .explanation import fallback_reading, incomplete
from .hints import fallback_hint, generate_hint

# M1a 边界：3 种讲法（default/worked_example/step_by_step）对应 cycle 0/1/2。
# 每题首次 + 1 次 retry。
MAX_ATTEMPTS = 2
# cycle 推进时 strategy 的固定映射；不要用 strategy+1（1+1=2 是没实现的 analogy）。
NEXT_STRATEGY = {0: 1, 1: 4, 4: None}
# 追问回答后直接回原交互阶段并重新 interrupt 同一题；其余入口回 student_turn 闸门。
# review_feedback 故意不在其中：判分后追问要回到 student_turn 反馈闸门。
FOLLOWUP_REENTER_NODES = frozenset({"review", "worked_example", "practice"})
# 已经出过反馈的阶段：追问可以讲错因/对照错答（after_feedback）。
AFTER_FEEDBACK_NODES = frozenset({"grade", "review_feedback"})
from .plan_runtime import PlanUnavailable, ordered_fallback_segments, session_plan
from .segment_assets import rows_for_segment as segment_rows
from .state import TeachingState


# 小于这个值的时间戳，按“秒”解释；否则按“毫秒”解释。
# 这样兼容旧 seed 里的 0/2400，也兼容 API 写入的 epoch ms。
_EPOCH_MS_THRESHOLD = 1_000_000_000_000


def _followup_return_node(last_node: Any) -> str:
    """追问回答后的落点：review/worked_example/practice 回原节点，其余回 student_turn。"""
    if isinstance(last_node, str) and last_node in FOLLOWUP_REENTER_NODES:
        return last_node
    return "student_turn"


def _state_int(state: TeachingState, key: str) -> int:
    """从 state 读取必填整数；缺失或类型不对时给出明确错误。"""
    value = state.get(key)
    if not isinstance(value, int):
        raise ValueError(
            f"state['{key}'] 需要 int，实际是 {type(value).__name__}"
        )
    return value


def _as_epoch_ms(value: Any) -> int | None:
    """把可能是“秒”或“毫秒”的时间戳统一成毫秒。"""
    if value is None:
        return None
    number = int(value)
    if number < _EPOCH_MS_THRESHOLD:
        return number * 1000
    return number


def _session_end_ms(session: dict[str, Any], now_ms: int) -> int:
    """计算课次结束时间（epoch ms）。

    优先用 lesson_session.ends_at；如果没有，则用 started_at + time_budget_s。
    两者都没有时，用 now_ms 兜底，保证 time_check 不会拿到 None。
    """
    ends_at_ms = _as_epoch_ms(session.get("ends_at"))
    if ends_at_ms is not None:
        return ends_at_ms

    started_at_ms = _as_epoch_ms(session.get("started_at")) or now_ms
    budget_s = int(session.get("time_budget_s") or 0)
    return started_at_ms + budget_s * 1000


# context 只给 LLM 看题干/材料；用白名单，避免新字段（provenance 等）带出答案。
_PUBLIC_ITEM_KEYS = {
    "item_version_id", "item_id", "knowledge_point_id", "purpose",
    "stem", "answer_type", "gradeable", "difficulty", "title",
}


def _public_item(row: dict[str, Any]) -> dict[str, Any]:
    """只保留可用于 prompt/UI 的公开字段，答案/解法/PII 一律丢弃。"""
    return {key: row[key] for key in _PUBLIC_ITEM_KEYS if key in row}


def _approved_candidates(
    repos: Repos | None,
    candidates: list[dict[str, Any]],
    *,
    purpose: ItemPurpose,
) -> list[dict[str, Any]]:
    """Drop candidates withdrawn/unapproved since prepare so they are never served."""
    items_repo = getattr(repos, "items", None)
    if items_repo is None:
        return list(candidates)
    result: list[dict[str, Any]] = []
    for candidate in candidates:
        version_id = candidate.get("item_version_id")
        if version_id is None:
            continue
        try:
            current = items_repo.by_version_id(int(version_id))
        except Exception:
            current = None
        if current is None:
            continue
        if "item_status" in current and int(current.get("item_status") or 0) != 0:
            continue
        if "is_current" in current and int(current.get("is_current") or 0) != 1:
            continue
        if "status" in current and int(current.get("status") or 0) != 4:
            continue
        if "purpose" in current and int(current.get("purpose") or 0) != int(purpose):
            continue
        result.append(candidate)
    return result


def _weak_kp_ids_from_entries(entries: list[dict[str, Any]]) -> list[int]:
    """从最近 lesson_summary 的 structured 里取 weak_kp_ids（支持 JSON 字符串）。"""
    summaries = [
        entry for entry in entries if entry.get("kind") == MemoryKind.LESSON_SUMMARY
    ]
    if not summaries:
        return []
    summaries.sort(key=lambda entry: int(entry.get("last_seen_at") or 0), reverse=True)
    structured = summaries[0].get("structured")
    if isinstance(structured, str):
        try:
            structured = json.loads(structured)
        except json.JSONDecodeError:
            structured = {}
    if not isinstance(structured, dict):
        return []
    raw = (
        structured.get("weak_kp_ids")
        or structured.get("weak_kps")
        or structured.get("weak_points")
        or []
    )
    result: list[int] = []
    for value in raw:
        if isinstance(value, dict):
            value = value.get("kp_id")
        try:
            kp_id = int(value)
        except (TypeError, ValueError):
            continue
        if kp_id not in result:
            result.append(kp_id)
    return result


def _fields_from_spec(value: Any) -> list[dict[str, Any]]:
    """从 answer_spec 里取出 UI 字段；只保留白名单，绝不返回 value/tolerance。"""
    if not value:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if isinstance(value, dict):
        fields = value.get("fields") or value.get("values") or []
        fields = fields if isinstance(fields, list) else []
    elif isinstance(value, list):
        fields = value
    else:
        return []
    allowed = ("key", "label", "unit", "kind")
    result: list[dict[str, Any]] = []
    for field in fields:
        if not isinstance(field, dict):
            continue
        public = {key: field[key] for key in allowed if key in field}
        if public:
            result.append(public)
    return result


def _submission_id(
    thread_id: str,
    item_version_id: int,
    cycle: int,
    attempt_no: int,
    source: int,
) -> str:
    """确定性 submission_id：同一 thread/item/cycle/attempt/source 得到同一个值。"""
    raw = f"{thread_id}:{item_version_id}:{cycle}:{attempt_no}:{source}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# 待判作答：保留原提交，不计 evidence、不算错、不消费题目；T08 可按 submission_id 重判。
_PENDING_GRADE_VERDICTS = frozenset(
    {int(Verdict.NEEDS_JUDGE), int(Verdict.ERROR)}
)


def _answer_verdict(row: dict[str, Any]) -> int | None:
    value = row.get("verdict")
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _is_pending_grade(row: dict[str, Any]) -> bool:
    """answer 行是否处于待判状态（needs_judge/error）。"""
    verdict = _answer_verdict(row)
    return verdict is not None and verdict in _PENDING_GRADE_VERDICTS


def _practice_rows(
    repos: Repos, student_id: int, kp_id: int, cycle: int | None = None
) -> list[dict[str, Any]]:
    """取某 KP 的 practice 作答行（可按 cycle 过滤）。"""
    return [
        row
        for row in repos.answers.list_for_kp(student_id, kp_id, cycle)
        if row.get("source") == AnswerSource.PRACTICE
        and row.get("item_version_id") is not None
    ]


def _projection_from_first_attempts(
    repos: Repos, student_id: int, kp_id: int, cycle: int
) -> tuple[int, int, int, float]:
    """从当前 cycle 首次 practice 作答重算投影（不信任增量）。"""
    getter = getattr(repos.answers, "first_attempts", None)
    if callable(getter):
        rows = getter(student_id, kp_id, cycle)
    else:
        rows = [
            row
            for row in repos.answers.list_for_kp(student_id, kp_id, cycle)
            if int(row.get("attempt_no") or 0) == 1
        ]
    practice_first = [
        row for row in rows if row.get("source") == AnswerSource.PRACTICE
    ]
    return first_attempt_projection(practice_first)


def _call_grader(
    grader: Grader,
    item: dict[str, Any],
    submitted: str,
    *,
    trace_id: str | None = None,
) -> GradeResult:
    """调用 grader；兼容不接受 trace_id 的旧实现/测试替身。"""
    if trace_id is not None:
        try:
            params = inspect.signature(grader).parameters
        except (TypeError, ValueError):
            params = {}
        if "trace_id" in params:
            return grader(item, submitted, trace_id=trace_id)
    return grader(item, submitted)


def regrade_original(
    grader: Grader, item: dict[str, Any] | None, submitted: str, trace_id: str
) -> tuple[int | None, float | None, str]:
    """The initial grade already retried. Allow exactly one explicit recovery call."""
    if item and item.get("item_status") != 1 and submitted is not None:
        try:
            result = _call_grader(grader, item, submitted, trace_id=trace_id)
            verdict = int(result.verdict)
            labels = {
                Verdict.CORRECT: "原答案正确。",
                Verdict.PARTIAL: "原答案部分正确。",
                Verdict.INCORRECT: "原答案有误。",
            }
            if verdict in labels and (result.score is None or 0 <= result.score <= 1):
                return verdict, result.score, labels[verdict] + str(result.detail or "")
        except Exception:
            pass
    return None, None, "待复核。已保留原答，暂不计分，也不算答错。"


def _grade_with_retry(
    grader: Grader,
    item: dict[str, Any],
    submitted: str,
    *,
    failure_prefix: str = "判分服务暂时不可用",
    trace_id: str | None = None,
) -> GradeResult:
    """grader 最多调用 2 次：异常或 needs_judge 时重试一次，仍失败按 needs_judge 返回。"""
    # A resumed checkpoint may still point to an item retired after it was served.
    if item.get("item_status") == 1:
        return GradeResult(verdict=Verdict.NEEDS_JUDGE, score=None, detail="题目已停用，不计分。")
    last: GradeResult | None = None
    for _ in range(2):
        try:
            result = _call_grader(grader, item, submitted, trace_id=trace_id)
        except Exception:  # noqa: BLE001 - 不让判分异常崩图
            last = GradeResult(
                verdict=Verdict.NEEDS_JUDGE,
                score=None,
                detail=failure_prefix,
            )
            continue
        if int(result.verdict) != int(Verdict.NEEDS_JUDGE):
            return result
        last = result
    if last is not None:
        return last
    return GradeResult(verdict=Verdict.NEEDS_JUDGE, score=None, detail=failure_prefix)


def _fallback_segments(material: dict[str, Any]) -> list[dict[str, Any]]:
    """没有 plan 时，把当前 KP 的 blocks 每 2 个分一段，最多 4 段。"""
    blocks = material.get("blocks", []) or []
    if not blocks:
        groups = [[]]
    else:
        # 最多 4 段；同时必须覆盖全部 block，不能静默丢内容。
        size = 2 if len(blocks) <= 8 else (len(blocks) + 3) // 4
        groups = [blocks[index : index + size] for index in range(0, len(blocks), size)]
        groups = groups[:4]

    segments: list[dict[str, Any]] = []
    for index, group in enumerate(groups):
        block_ids = [
            int(block["id"])
            for block in group
            if block.get("id") is not None
        ]
        title = "与".join(
            str(block.get("title") or "").strip()
            for block in group
            if block.get("title")
        ) or f"第 {index + 1} 段"
        segments.append(
            {
                "segment_id": f"seg:{index}",
                "title": title[:40],
                "block_ids": block_ids,
                "goal": "讲清这一段的定义、公式和例子",
            }
        )
    return segments


def _valid_segments(
    raw: Any,
    allowed_block_ids: set[int],
) -> list[dict[str, Any]] | None:
    """校验 LLM 返回的 plan；不合法就返回 None，让调用方用 fallback。"""
    if not isinstance(raw, list) or not raw or len(raw) > 4:
        return None

    cleaned: list[dict[str, Any]] = []
    covered: set[int] = set()
    seen_segment_ids: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            return None
        block_ids = item.get("block_ids")
        if not isinstance(block_ids, list) or not block_ids:
            return None
        try:
            ids = [int(value) for value in block_ids]
        except (TypeError, ValueError):
            return None
        if any(value not in allowed_block_ids for value in ids):
            return None
        if len(ids) != len(set(ids)):
            return None
        if set(ids) & covered:
            return None
        if len(allowed_block_ids) <= 12 and not (1 <= len(ids) <= 3):
            return None
        segment_id = str(item.get("segment_id") or f"seg:{index}")
        if segment_id in seen_segment_ids:
            return None
        seen_segment_ids.add(segment_id)
        cleaned.append(
            {
                "segment_id": segment_id,
                "title": str(item.get("title") or f"第 {index + 1} 段"),
                "block_ids": ids,
                "goal": str(item.get("goal") or ""),
            }
        )
        covered.update(ids)

    # 不能漏掉任何 block；漏了就让 fallback 接管。
    if allowed_block_ids and covered != allowed_block_ids:
        return None
    return cleaned


def _valid_prebuilt_segments(
    raw: Any,
    allowed_block_ids: set[int],
) -> list[dict[str, Any]] | None:
    """Validate segments projected from a stored default plan (no model call).

    Context units may repeat across segments; main units must cover every
    allowed block exactly once and remain in source order.
    """
    if not isinstance(raw, list) or not raw:
        return None
    cleaned: list[dict[str, Any]] = []
    covered_main: set[int] = set()
    seen_ids: set[str] = set()
    last_order = -1
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            return None
        block_ids = item.get("block_ids")
        if not isinstance(block_ids, list) or not block_ids:
            return None
        try:
            ids = [int(value) for value in block_ids]
        except (TypeError, ValueError):
            return None
        if len(ids) != len(set(ids)) or any(value not in allowed_block_ids for value in ids):
            return None
        raw_main = item.get("main_block_ids")
        try:
            main_ids = [int(value) for value in raw_main] if isinstance(raw_main, list) else ids
        except (TypeError, ValueError):
            return None
        if any(value not in ids for value in main_ids) or not main_ids:
            return None
        if set(main_ids) & covered_main:
            return None
        if any(value <= last_order for value in main_ids):
            return None
        segment_id = str(item.get("segment_id") or f"plan:{index}")
        if segment_id in seen_ids:
            return None
        seen_ids.add(segment_id)
        cleaned.append({
            "segment_id": segment_id,
            "title": str(item.get("title") or f"第 {index + 1} 段"),
            "goal": str(item.get("goal") or ""),
            "block_ids": ids,
            "main_block_ids": main_ids,
            "display_intent": item.get("display_intent"),
            "plan_version_id": item.get("plan_version_id"),
            "plan_order": item.get("plan_order"),
        })
        covered_main.update(main_ids)
        last_order = max(main_ids)
    if allowed_block_ids and covered_main != allowed_block_ids:
        return None
    return cleaned


def begin(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    now_ms: int,
) -> dict[str, Any]:
    """读取/恢复 active 课次；注入 lesson_session_id / ends_at_ms / chapter_complete。

    边界（重要）：
    - 不创建 lesson_session，不扣课时；创建和扣费由 API 的 begin-lesson 事务负责。
    - 先取 active；只有不存在 active 时才清理 stale scheduled 课次。
    - 过期（甚至超过 40 分钟 + grace）的 active 课次不能静默过期：仍加载，
      交给 `route_after_begin` 的 `time_check` 路由到 `summary` 以 TIMEOUT 收尾。
    - 新 thread 时补上本节默认字段；resume 时保留已有字段，不覆盖进度。
    """
    # 1. 先取学生和章节；这两个值由 API 在启动 graph 时放进 state。
    student_id = _state_int(state, "student_id")
    chapter_id = _state_int(state, "chapter_id")

    # 2. 先查当前 active 课次（一个学生同章最多一个 active）。
    #    overdue active 必须保持可加载，才能由 summary 结算（写 memory/event/ENDED）。
    session = repos.sessions.get_active(student_id, chapter_id)
    if session is None:
        # 没有 active 时才做一次幂等清理（只处理未开始的 stale scheduled）。
        repos.sessions.expire_stale(now_ms)
        session = repos.sessions.get_active(student_id, chapter_id)
    if session is None:
        raise RuntimeError(
            "没有 active lesson_session：请先由 API 的 begin-lesson 创建课次并扣课时"
        )

    session_id = int(session["id"])

    # ctx 用于 trace；同时校验 API 传入的 lesson_session_id 没有串到别的课次。
    if ctx.lesson_session_id and int(ctx.lesson_session_id) != session_id:
        raise RuntimeError(
            "RunContext.lesson_session_id 与 active lesson_session 不一致"
        )

    ends_at_ms = _session_end_ms(session, now_ms)

    # 4. 章节是否已经掌握：ChapterStatus.MASTERED（见 v_chapter_progress）。
    #    这个标记只用于 begin 之后选择 summary 还是 prepare。
    progress = repos.progress.chapter_progress(student_id, chapter_id)
    chapter_complete = bool(progress and progress.get("status") == ChapterStatus.MASTERED)

    # 5. 新 thread 的默认值：只在字段不存在时写入，避免 resume 时覆盖已有进度。
    defaults: dict[str, Any] = {
        "current_item_version_id": None,
        "explain_segments": None,
        "explain_plan_key": None,
        "explain_index": 0,
        "explain_done": False,
        "kp_outcome": None,
        "review_done": False,
        "review_timeout": False,
        "review_items": [],
        "review_index": 0,
        "review_deadline_ms": 0,
        "review_result": None,
        "last_node": None,
        "pending_question": None,
        "last_verdict": None,
        "last_feedback": None,
        "last_submission": None,
        "hint_level": 0,
        "hint_text": None,
        "submission": None,
        "example_result": None,
        "context_pack": {},
        "memory_pack": {},
    }
    updates = {key: value for key, value in defaults.items() if key not in state}

    # 6. 这些字段每次 begin 都从课次/视图刷新。
    updates.update(
        {
            "lesson_session_id": session_id,
            "ends_at_ms": ends_at_ms,
            "chapter_complete": chapter_complete,
        }
    )
    return updates


def prepare(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
) -> dict[str, Any]:
    """选当前 KP；装配 context_pack + memory_pack；首次进入章节时补齐 kp_progress。

    选中 pending 知识点并校验内容存在后，会把它标为 current（同章唯一游标）。

    返回的关键字段：
    - kp_id / context_pack / memory_pack
    - strategy / cycle / answer_attempt
    - assessment_mode / threshold / min_evidence

    如果章节已经没有可选 KP，返回 kp_id=None，让图路由到 summary。
    """
    _ = ctx  # ctx 目前只用于 trace；prepare 不直接写 trace 表

    student_id = _state_int(state, "student_id")
    chapter_id = _state_int(state, "chapter_id")

    # 1. 取本章所有 KP 进度；第一次进入章节时补 pending 行。
    rows = repos.progress.list_for_chapter(student_id, chapter_id)
    if not rows:
        repos.progress.seed_for_chapter(student_id, chapter_id)
        rows = repos.progress.list_for_chapter(student_id, chapter_id)

    if not rows:
        # 没有 KP 进度，通常表示章节没有可教内容；交给上层 summary/错误处理。
        return {"kp_id": None, "context_pack": {}, "memory_pack": {}}

    # 2. 选 KP：
    #    - state 里已有 kp_id 且对应行是可教状态（current/pending）时优先；
    #    - 否则用 DB 中的 status=current；
    #    - 再否则用第一个 pending。
    wanted_kp_id = state.get("kp_id")
    wanted_row = next(
        (row for row in rows if row.get("kp_id") == wanted_kp_id),
        None,
    )
    current_row = next(
        (row for row in rows if row.get("status") == KPStatus.CURRENT),
        None,
    )
    pending_row = next(
        (row for row in rows if row.get("status") == KPStatus.PENDING),
        None,
    )

    if wanted_row is not None and wanted_row.get("status") in (
        KPStatus.CURRENT,
        KPStatus.PENDING,
    ):
        # next_kp/re-explain 或 checkpoint 已明确指定可教的 KP，优先使用。
        selected_row = wanted_row
    elif current_row is not None:
        # 否则以 DB 中的 current 为准。
        selected_row = current_row
    else:
        selected_row = pending_row

    if selected_row is None:
        # 全部 passed/abandoned，或没有可教的 KP。
        return {"kp_id": None, "context_pack": {}, "memory_pack": {}}

    selected_kp_id = int(selected_row["kp_id"])

    # 3. 只读当前 KP 的内容；不要塞整章。
    kp = repos.content.kp(selected_kp_id)
    if kp is None:
        raise RuntimeError(f"knowledge_point 不存在：kp_id={selected_kp_id}")

    # 3.1 被选中的知识点必须在 DB 中成为唯一的 current 游标：
    #     - 已经是 current：不重复写，避免 state_version 无意义递增；
    #     - 是 pending：mark 会在同一事务里把同章旧 current 降回 pending，
    #       满足 ux_kp_current；放在内容校验之后，避免内容缺失时留下半截游标。
    if selected_row.get("status") == KPStatus.PENDING:
        repos.progress.mark(student_id, selected_kp_id, KPStatus.CURRENT)

    blocks = repos.content.blocks(selected_kp_id)
    equations = repos.content.equations(selected_kp_id)
    visuals = repos.content.visuals(selected_kp_id)
    subject = repos.content.subject(chapter_id) or {}
    items = repos.items.approved_for_kp(selected_kp_id) or []

    # 4. 分成例题/练习题，并去掉答案/解法，避免 context_pack 泄漏答案。
    examples = [
        _public_item(row)
        for row in items
        if row.get("purpose") == ItemPurpose.EXAMPLE
    ]
    practice_items = [
        _public_item(row)
        for row in items
        if row.get("purpose") == ItemPurpose.PRACTICE
    ]

    # 5. memory pack 只取当前 KP + 最近 summary + confirmed 偏好。
    memory_entries = repos.memory.load_pack(student_id, selected_kp_id)

    # 6. 同一个 KP 的重讲保留 strategy/cycle；跨课次继续 current KP 时从 DB 恢复；
    #    补救轮次的 pending 也有独立 cycle，首次进入普通 KP 才默认 0。
    same_kp = state.get("kp_id") == selected_kp_id
    if same_kp and "strategy" in state:
        strategy = int(state["strategy"])
        cycle = int(state.get("cycle", 0))
    else:
        strategy = int(selected_row.get("strategy", 0) or 0)
        cycle = int(selected_row.get("cycle", 0) or 0)

    # 6.1 课次固定版本的计划：命中则按来源单元裁剪本 KP 的材料与分段；
    #     旧课次（无 plan_version_id）保持原有读法并标明能力受限；固定版本
    #     无法投影时退回原文顺序（不调用规划模型）。
    session_id = state.get("lesson_session_id") or ctx.lesson_session_id
    plan_capability = "legacy_limited"
    plan_version_id: int | None = None
    plan_segments: list[dict[str, Any]] | None = None
    plan_reason = "no_versioned_plan"
    plan_limited = False
    context_pack: dict[str, Any] = {
        "subject": subject,
        "kp": kp,
        "blocks": blocks,
        "equations": equations,
        "visuals": visuals,
        "examples": examples,
        "practice_items": practice_items,
    }
    plan_key = f"{selected_kp_id}:{strategy}:{cycle}"
    plans_repo = getattr(repos, "plans", None)
    session_row = None
    if session_id is not None:
        try:
            session_row = repos.sessions.get(int(session_id))
        except Exception:
            session_row = None
        if isinstance(session_row, dict):
            if session_row.get("plan_version_id") is not None:
                plan_version_id = int(session_row["plan_version_id"])
            plan_limited = bool(session_row.get("plan_limited"))
    if plan_version_id is not None:
        plan_row = None
        if plans_repo is not None:
            try:
                plan_row = plans_repo.for_session(int(session_id))
            except Exception:
                plan_row = None
        if plan_row is not None:
            try:
                raw_plan = plan_row.get("plan")
                raw_structure = plan_row.get("structure")
                if raw_plan is None and plan_row.get("plan_json"):
                    raw_plan = json.loads(plan_row["plan_json"])
                if raw_structure is None and plan_row.get("structure_json"):
                    raw_structure = json.loads(plan_row["structure_json"])
                plan_row = dict(plan_row)
                plan_row["plan"] = raw_plan
                plan_row["structure"] = raw_structure
                projected = session_plan(
                    plan_row, kp, repos=repos, strategy=strategy, cycle=cycle,
                )
            except (PlanUnavailable, ValueError, TypeError, json.JSONDecodeError) as exc:
                reason = getattr(exc, "reason", "plan_invalid")
                plan_segments = ordered_fallback_segments(blocks)
                plan_capability = "legacy_limited"
                plan_reason = str(reason)
                plan_key = f"{selected_kp_id}:{strategy}:{cycle}:plan:{plan_version_id}:ordered"
                context_pack["plan"] = {
                    "mode": "legacy_limited",
                    "capability": "limited",
                    "reason": plan_reason,
                    "version_id": plan_version_id,
                }
            else:
                context_pack = {
                    "subject": subject,
                    "kp": kp,
                    "blocks": projected["blocks"],
                    "equations": projected["equations"],
                    "visuals": projected["visuals"],
                    "examples": examples,
                    "practice_items": practice_items,
                    "plan": projected["plan"],
                }
                plan_segments = projected["segments"]
                plan_key = projected["explain_plan_key"]
                plan_capability = "structured"
                plan_reason = ""
                plan_version_id = int(plan_row.get("id") or plan_version_id)
        else:
            plan_segments = ordered_fallback_segments(blocks)
            plan_capability = "legacy_limited"
            plan_reason = "plan_unavailable"
            plan_key = f"{selected_kp_id}:{strategy}:{cycle}:plan:{plan_version_id}:ordered"
            context_pack["plan"] = {
                "mode": "legacy_limited",
                "capability": "limited",
                "reason": plan_reason,
                "version_id": plan_version_id,
            }
    else:
        if plan_limited:
            # New session on legacy data without a structure snapshot: keep the
            # original block order and mark limited capability, no model planning.
            plan_segments = ordered_fallback_segments(blocks)
            plan_reason = "no_versioned_plan"
            plan_key = f"{selected_kp_id}:{strategy}:{cycle}:ordered"
        context_pack["plan"] = {
            "mode": "legacy_limited",
            "capability": "limited",
            "reason": plan_reason,
        }
    memory_pack: dict[str, Any] = {
        "kp_id": selected_kp_id,
        "entries": memory_entries,
    }

    # 7. 每次进入 KP 都清空上一次交互的临时 payload；当前题由 practice/example 再选。
    updates: dict[str, Any] = {
        "kp_id": selected_kp_id,
        "context_pack": context_pack,
        "memory_pack": memory_pack,
        "strategy": strategy,
        "cycle": cycle,
        "answer_attempt": 1,
        "explain_plan_key": plan_key,
        "plan_version_id": plan_version_id,
        "plan_capability": plan_capability,
        "plan_segments": plan_segments,
        "kp_outcome": None,
        "assessment_mode": int(
            kp.get("assessment_mode", AssessmentMode.EVIDENCE)
        ),
        "threshold": float(kp.get("threshold", 0.8)),
        "min_evidence": int(kp.get("min_evidence", 0)),
        "current_item_version_id": None,
        "submission": None,
        "example_result": None,
        "review_result": None,
        "last_node": None,
        "pending_question": None,
        "last_verdict": None,
        "last_feedback": None,
        "last_submission": None,
        "hint_level": 0,
        "hint_text": None,
    }

    # 同一个 kp/strategy/cycle 的 plan 可以复用；换了作用域才重置。
    if state.get("explain_plan_key") != plan_key:
        updates.update(
            {
                "explain_segments": None,
                "explain_index": 0,
                "explain_done": False,
            }
        )
    return updates


def review_prev(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """有上节 lesson_summary 时，从 weak_kp_ids 抽最多 2 道复习题；没有则跳过。

    不随机复习：没有上节 summary、没有 weak KPs、或没有可用题时，
    直接 review_done=True，让图去 explain_kp。
    `now_ms` 只用于设置 5 分钟复习截止时间；不传则交给 review 设置。
    """
    _ = ctx  # ctx 目前只用于 trace

    student_id = _state_int(state, "student_id")
    chapter_id = _state_int(state, "chapter_id")

    def skip() -> dict[str, Any]:
        return {
            "review_done": True,
            "review_timeout": False,
            "review_items": [],
            "review_index": 0,
            "review_deadline_ms": 0,
        }

    # 补救轮次直接练习目标知识点，避免先重复上一课的诊断题。
    if state.get("review_done", False) or int(state.get("cycle") or 0) >= ROUND_SIZE:
        return skip()

    # 1. 取最近的 lesson_summary（kind=3）。
    entries = repos.memory.load_pack(student_id, None, limit=20, chapter_id=chapter_id)
    summaries = [
        entry
        for entry in entries
        if entry.get("kind") == MemoryKind.LESSON_SUMMARY
    ]
    if not summaries:
        return skip()

    summaries.sort(
        key=lambda entry: int(entry.get("last_seen_at") or 0),
        reverse=True,
    )
    latest = summaries[0]

    # 2. structured 是 JSON；优先找 weak_kp_ids，兼容 weak_kps/weak_points。
    structured = latest.get("structured")
    if isinstance(structured, str):
        try:
            structured = json.loads(structured)
        except json.JSONDecodeError:
            structured = {}
    if not isinstance(structured, dict):
        structured = {}

    raw_weak = (
        structured.get("weak_kp_ids")
        or structured.get("weak_kps")
        or structured.get("weak_points")
        or []
    )
    weak_kp_ids: list[int] = []
    for value in raw_weak:
        if isinstance(value, dict):
            value = value.get("kp_id")
        try:
            kp_id = int(value)
        except (TypeError, ValueError):
            continue
        if kp_id not in weak_kp_ids:
            weak_kp_ids.append(kp_id)

    # 当前正在教学的 KP 会在本节正式讲解/练习，不占用上节复习名额。
    current_kp_id = state.get("kp_id")
    if current_kp_id is not None:
        weak_kp_ids = [
            kp_id for kp_id in weak_kp_ids if kp_id != int(current_kp_id)
        ]

    if not weak_kp_ids:
        # 上节没有记录薄弱 KP，或仅剩当前 KP：不要为了回顾而回顾。
        return skip()

    # 3. 只从 approved practice 里选；按 weak KPs 顺序，最多 2 题。
    items = repos.items.approved_for_chapter(
        chapter_id, purpose=ItemPurpose.PRACTICE
    ) or []

    by_kp: dict[int, list[int]] = {}
    for item in items:
        kp_id = item.get("knowledge_point_id", item.get("kp_id"))
        version_id = item.get("item_version_id")
        if kp_id is None or version_id is None:
            continue
        by_kp.setdefault(int(kp_id), []).append(int(version_id))

    selected: list[int] = []
    for kp_id in weak_kp_ids:
        for version_id in by_kp.get(kp_id, []):
            if version_id not in selected:
                selected.append(version_id)
            if len(selected) >= 2:
                break
        if len(selected) >= 2:
            break

    if not selected:
        return skip()

    deadline_ms = 0
    if now_ms is not None:
        deadline_ms = int(now_ms) + 5 * 60 * 1000
        ends_at_ms = int(state.get("ends_at_ms") or 0)
        if ends_at_ms:
            deadline_ms = min(deadline_ms, ends_at_ms)

    return {
        "review_done": False,
        "review_timeout": False,
        "review_items": selected,
        "review_index": 0,
        "review_deadline_ms": deadline_ms,
    }


def review(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    now_ms: int,
    event: dict[str, Any] | None = None,
) -> Command:
    """interrupt 出第 review_index 道复习题；只收答案，不判分、不写库。

    超时处理：不直接结束本节，也不继续做题；设置 review_done=True、
    review_timeout=True，跳到 explain_kp。后续 explain_kp 可以根据
    review_timeout 先做一段薄弱点回顾，再进入本章讲解。
    """
    _ = ctx  # ctx 目前只用于 trace

    review_items = [int(value) for value in state.get("review_items", [])]
    index = int(state.get("review_index", 0) or 0)

    # 没有题、或复习已经完成：直接进入本章讲解。
    if state.get("review_done", False) or not review_items:
        return Command(
            goto="review_end",
            update={
                "review_done": True,
                "review_timeout": False,
                "submission": None,
                "review_result": None,
                "current_item_version_id": None,
            },
        )

    if index < 0 or index >= len(review_items):
        return Command(
            goto="review_end",
            update={
                "review_done": True,
                "review_timeout": False,
                "submission": None,
                "review_result": None,
                "current_item_version_id": None,
            },
        )

    deadline_ms = int(state.get("review_deadline_ms") or 0)
    if deadline_ms <= 0:
        # 正常路径由 review_prev 设置；这里兜底，方便单测/直接调用。
        deadline_ms = int(now_ms) + 5 * 60 * 1000

    # 课次到点（40 分钟时间盒）：直接结束本节，不再出新复习题。
    ends_at_ms = int(state.get("ends_at_ms") or 0)
    if ends_at_ms and now_ms >= ends_at_ms:
        return Command(
            goto="summary",
            update={
                "review_done": True,
                "review_timeout": False,
                "submission": None,
                "review_result": None,
                "current_item_version_id": None,
                "last_feedback": "本节时间已到，进入总结。",
            },
        )

    # 复习 5 分钟到点：跳过剩余复习题，但不结束本节；让 explain_kp 先回顾再讲本章。
    if now_ms >= deadline_ms:
        return Command(
            goto="review_end",
            update={
                "review_done": True,
                "review_timeout": True,
                "review_deadline_ms": deadline_ms,
                "submission": None,
                "review_result": None,
                "current_item_version_id": None,
                "last_feedback": "复习时间到，接下来先回顾薄弱点，再进行本章讲解。",
            },
        )

    version_id = review_items[index]
    item = repos.items.by_version_id(version_id)
    if item is None:
        return Command(
            goto="review_end",
            update={
                "review_done": True,
                "review_timeout": False,
                "review_deadline_ms": deadline_ms,
                "submission": None,
                "review_result": None,
                "current_item_version_id": None,
                "last_feedback": "复习题暂时不可用，先进入本章讲解。",
            },
        )

    payload = {
        "type": "review_question",
        "q_id": version_id,
        "stem": item.get("stem", ""),
        "answer_type": int(item.get("answer_type", 3)),
        "fields": _fields_from_spec(item.get("answer_spec")),
        "index": index,
        "total": len(review_items),
        "deadline_ms": deadline_ms,
    }

    # 显式 continue（如前端重复点击/恢复）在未到 deadline 时无害重出当前题；
    # 自循环回到 review 重新 interrupt 同一 q_id，不推进 review_index。
    if event is not None:
        event_type = get_event_type(event)
        if event_type is EventType.CONTINUE:
            return Command(
                goto="review",
                update={
                    "current_item_version_id": version_id,
                    "submission": None,
                    "review_result": None,
                    "review_deadline_ms": deadline_ms,
                },
            )

    # interrupt 前先把当前题号写进 checkpoint，避免 resume 重跑时换题/丢追问上下文。
    if event is None and state.get("current_item_version_id") != version_id:
        return Command(
            goto="review",
            update={
                "current_item_version_id": version_id,
                "submission": None,
                "review_result": None,
                "review_deadline_ms": deadline_ms,
            },
        )

    # interrupt 会暂停；resume 时节点从头重跑，event 为 resume 值。
    if event is None:
        event = interrupt(payload)
    if not isinstance(event, dict):
        raise ValueError("review 的 resume 值必须是 dict")

    event_type = get_event_type(event)
    if event_type is EventType.CONTINUE:
        # resume 值本身是 continue：同样重出当前题，不进入判分/下一题。
        return Command(
            goto="review",
            update={
                "current_item_version_id": version_id,
                "submission": None,
                "review_result": None,
                "review_deadline_ms": deadline_ms,
            },
        )

    if event_type is EventType.QUESTION:
        text = str(event.get("text", "")).strip()
        if not text:
            raise ValueError("question 事件缺少 text")
        return Command(
            goto="student_turn",
            update={
                "current_item_version_id": version_id,
                "last_node": "review",
                "pending_question": text,
                "review_deadline_ms": deadline_ms,
                "review_timeout": False,
            },
        )

    if event_type is EventType.SUBMIT:
        return Command(
            goto="review_grade",
            update={
                "current_item_version_id": version_id,
                "submission": event,
                "review_result": None,
                "review_deadline_ms": deadline_ms,
                "review_timeout": False,
            },
        )

    raise ValueError(f"review 不接受 event.type={event_type!r}")


def review_grade(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    grader: Grader,
    now_ms: int,
) -> Command:
    """判当前复习题：写 answer(source=2)，不更新 kp_progress/mastery。

    判分后暂停在 student_turn 的 review_feedback 闸门（学生看完反馈再 continue/
    question，不提供 retry）：
    - 保存 review_result（item_version_id/verdict/score/detail/feedback/index/
      total/has_more）与 last_feedback；推进 review_index/review_done；
    - 还有题 → 闸门 continue 后回 review；没有题 → 闸门 continue 后 review_end。
    """
    student_id = _state_int(state, "student_id")
    tenant_id = _state_int(state, "tenant_id")
    lesson_session_id = _state_int(state, "lesson_session_id")

    review_items = [int(value) for value in state.get("review_items", [])]
    index = int(state.get("review_index", 0) or 0)
    if index < 0 or index >= len(review_items):
        return Command(
            goto="review_end",
            update={
                "review_done": True,
                "review_timeout": False,
                "submission": None,
                "review_result": None,
                "current_item_version_id": None,
            },
        )

    submission = state.get("submission")
    if not isinstance(submission, dict):
        raise ValueError("review_grade 需要 state['submission']")

    version_id = review_items[index]
    item = repos.items.by_version_id(version_id)
    if item is None:
        raise RuntimeError(f"review item_version 不存在：{version_id}")

    answer = submission.get("answer", submission.get("submitted"))
    if isinstance(answer, str):
        submitted = answer
    else:
        submitted = json.dumps(answer, ensure_ascii=False, sort_keys=True)

    result = _grade_with_retry(
        grader,
        item,
        submitted,
        failure_prefix="复习判分暂时不可用",
        trace_id=ctx.trace_id,
    )

    verdict = int(result.verdict)
    score = result.score
    detail = result.detail or ""
    cycle = int(state.get("cycle", 0) or 0)
    strategy = int(state.get("strategy", 0) or 0)

    # review 是诊断题：固定 attempt_no=1；唯一键已包含 source，不会和 practice 撞。
    submission_id = _submission_id(
        ctx.thread_id,
        version_id,
        cycle,
        1,
        int(AnswerSource.DIAGNOSTIC),
    )
    repos.answers.insert(
        submission_id=submission_id,
        tenant_id=tenant_id,
        student_id=student_id,
        lesson_session_id=lesson_session_id,
        item_version_id=version_id,
        cycle=cycle,
        attempt_no=1,
        strategy=strategy,
        submitted=submitted,
        verdict=verdict,
        score=score,
        source=int(AnswerSource.DIAGNOSTIC),
        time_s=float(submission.get("think_s") or 0),
        trace_id=ctx.trace_id,
        created_at=now_ms,
    )
    if repos.events is not None:
        repos.events.log(
            tenant_id=tenant_id,
            student_id=student_id,
            lesson_session_id=lesson_session_id,
            client_event_id=submission_id,
            name=int(EventName.ANSWER_SUBMITTED),
            props=json.dumps(
                {
                    "item_version_id": version_id,
                    "kp_id": item.get("knowledge_point_id"),
                    "verdict": verdict,
                    "score": score,
                    "source": int(AnswerSource.DIAGNOSTIC),
                },
                ensure_ascii=False,
            ),
            source=2,
            trace_id=ctx.trace_id,
            created_at=now_ms,
        )

    next_index = index + 1
    has_more = next_index < len(review_items)

    if detail:
        feedback = detail
    elif verdict == Verdict.CORRECT:
        feedback = "复习题答对了。"
    else:
        feedback = "这道复习题还需要再看一下。"

    review_result = {
        "item_version_id": version_id,
        "verdict": verdict,
        "score": score,
        "detail": detail,
        "feedback": feedback,
        "index": index,
        "total": len(review_items),
        "has_more": has_more,
    }
    update: dict[str, Any] = {
        "review_index": next_index,
        "review_done": not has_more,
        "review_timeout": False,
        "submission": None,
        "last_feedback": feedback,
        "last_submission": submission,
        "review_result": review_result,
        "last_node": "review_feedback",
    }
    return Command(goto="student_turn", update=update)


def _merge_thin_segments(
    segments: list[dict[str, Any]], material: dict[str, Any]
) -> list[dict[str, Any]]:
    """把只有标题/一两句话的过薄讲解段并入相邻段，避免“标题段”单独成段。

    仅当 blocks 带有文本信息时生效（单测里只给 id 的轻量 blocks 保持原样）。
    """
    texts: dict[int, str] = {}
    for block in material.get("blocks") or []:
        if not isinstance(block, dict) or block.get("id") is None:
            continue
        if "text" not in block:
            continue
        try:
            texts[int(block["id"])] = str(block.get("text") or "")
        except (TypeError, ValueError):
            continue
    if not texts:
        return segments

    def segment_chars(segment: dict[str, Any]) -> tuple[int, int]:
        seg_texts = []
        for value in segment.get("block_ids") or []:
            try:
                seg_texts.append(texts.get(int(value), ""))
            except (TypeError, ValueError):
                continue
        if not seg_texts:
            return 0, 0
        return sum(len(text) for text in seg_texts), max(len(text) for text in seg_texts)

    def is_thin(segment: dict[str, Any]) -> bool:
        total, longest = segment_chars(segment)
        return total > 0 and longest < 120 and total < 220

    cleaned = [dict(segment) for segment in segments if isinstance(segment, dict)]
    while len(cleaned) > 1:
        merged_any = False
        for index, segment in enumerate(cleaned):
            if not is_thin(segment):
                continue
            if index + 1 < len(cleaned):
                nxt = cleaned[index + 1]
                merged = dict(nxt)
                merged["block_ids"] = list(segment.get("block_ids") or []) + list(
                    nxt.get("block_ids") or []
                )
                cleaned[index : index + 2] = [merged]
                merged_any = True
                break
            # 末尾过薄段只在并入后仍不算过长时并回前一段；避免把主体内容合成一大段。
            prev = cleaned[index - 1]
            prev_total, _ = segment_chars(prev)
            thin_total, _ = segment_chars(segment)
            if prev_total + thin_total <= 500:
                merged = dict(prev)
                merged["block_ids"] = list(prev.get("block_ids") or []) + list(
                    segment.get("block_ids") or []
                )
                cleaned[index - 1 : index + 1] = [merged]
                merged_any = True
        if not merged_any:
            break
    return cleaned


def explain_plan(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    planner: Planner,
) -> dict[str, Any]:
    """让 Planner 把当前 KP 拆成 1–4 段；失败时用确定性分组。

    这个节点和 review 可以并行：只写 explain_segments/explain_index，
    不改 review 状态；explain_kp 直接读 plan 开始讲。
    """
    _ = repos

    material = state.get("context_pack", {}) or {}
    kp = material.get("kp", {}) or {}
    strategy = int(state.get("strategy", 0) or 0)
    cycle = int(state.get("cycle", 0) or 0)
    planner_state = dict(state)
    planner_state["trace_id"] = ctx.trace_id
    kp_id = state.get("kp_id") or kp.get("id")
    legacy_plan_key = f"{kp_id}:{strategy}:{cycle}"

    allowed_block_ids = {
        int(block["id"])
        for block in material.get("blocks", [])
        if block.get("id") is not None
    }

    prebuilt = state.get("plan_segments")
    if isinstance(prebuilt, list) and prebuilt:
        plan_key = str(state.get("explain_plan_key") or legacy_plan_key)
        if state.get("explain_segments"):
            return {}
        segments = _valid_prebuilt_segments(prebuilt, allowed_block_ids)
        capability = str(state.get("plan_capability") or "legacy_limited")
        if segments is None:
            # Fixed plan projection failed validation: preserve original order.
            segments = _fallback_segments(material)
            capability = "legacy_limited"
        return {
            "explain_segments": segments,
            "explain_plan_key": plan_key,
            "explain_index": 0,
            "explain_done": False,
            "plan_capability": capability,
        }

    plan_key = legacy_plan_key
    # 防重入：同 KP/strategy/cycle 已经有 plan 就不要再调 Planner。
    if state.get("explain_plan_key") == plan_key and state.get("explain_segments"):
        return {}

    try:
        raw = planner.plan_segments(kp, material, planner_state, strategy)
    except Exception:
        raw = []

    segments = _valid_segments(raw, allowed_block_ids)
    if segments is None:
        segments = _fallback_segments(material)
    segments = _merge_thin_segments(segments, material)

    return {
        "explain_segments": segments,
        "explain_plan_key": plan_key,
        "explain_index": 0,
        "explain_done": False,
    }


def explain_kp(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    teacher: Teacher,
) -> dict[str, Any]:
    """按当前 KP 慢讲；流式输出 token；不写 DB。

    - Teacher 通过 on_chunk 吐文本片段；节点用 get_stream_writer() 转成
      `explain_chunk` 事件，供 API/前端流式展示。
    - review_timeout=True：Teacher 的 prompt 先回顾 weak KPs；讲完后清掉标记。
    - LLM 失败/空输出：使用确定性模板，不让图崩。
    """
    _ = repos

    # 防重入：当前 KP 的段已经全部讲完，直接跳过本节点。
    if state.get("explain_done", False):
        return Command(goto="worked_example", update={"last_node": "explain_kp"})

    context_pack = state.get("context_pack", {}) or {}
    kp = context_pack.get("kp", {}) or {}
    strategy = int(state.get("strategy", 0) or 0)

    # explain_plan 可能和 review 并行；如果 plan 还没到/失败，用确定性分组兜底。
    segments = state.get("explain_segments") or _fallback_segments(context_pack)
    index = int(state.get("explain_index", 0) or 0)
    index = max(0, min(index, len(segments) - 1))
    segment = segments[index]
    is_last_segment = index >= len(segments) - 1

    block_ids = {
        int(value)
        for value in segment.get("block_ids", [])
        if value is not None
    }
    all_blocks = context_pack.get("blocks", []) or []
    blocks = (
        [block for block in all_blocks if block.get("id") in block_ids]
        if block_ids
        else all_blocks
    )


    weak_kps: list[dict[str, Any]] = []
    if state.get("review_timeout"):
        memory_pack = state.get("memory_pack") or {}
        entries = memory_pack.get("entries", []) if isinstance(memory_pack, dict) else []
        for weak_id in _weak_kp_ids_from_entries(entries)[:3]:
            title = ""
            if repos is not None and repos.content is not None:
                row = repos.content.kp(weak_id)
                if row:
                    title = str(row.get("title") or "")
            weak_kps.append({"kp_id": weak_id, "title": title})

    material = {
        "subject": context_pack.get("subject", {}),
        "kp": kp,
        "segment": segment,
        "blocks": blocks,
        "equations": segment_rows(
            context_pack, segment, segments, index, kind="equation"
        ),
        "visuals": segment_rows(
            context_pack, segment, segments, index, kind="visual"
        ),
        "weak_kps": weak_kps,
    }

    writer = None
    try:
        writer = get_stream_writer()
    except Exception:  # 不在 graph 的流式上下文里（单测/直接调用）
        writer = None

    chunks: list[str] = []

    def on_chunk(text: str) -> None:
        """Teacher 每吐一段，就累积并转发给图的外部 stream。"""
        if not text:
            return
        chunks.append(text)
        if writer is not None:
            try:
                writer(
                    {
                        "type": "explain_chunk",
                        "node": "explain_kp",
                        "segment_index": index,
                        "segment_id": segment.get("segment_id"),
                        "text": text,
                    }
                )
            except Exception:
                # 流式通道断开不应该影响最终 state 落盘。
                pass

    teacher_state = dict(state)
    teacher_state["trace_id"] = ctx.trace_id

    explanation: Explanation
    try:
        stream_fn = getattr(teacher, "explain_stream", None)
        if callable(stream_fn):
            explanation = stream_fn(
                kp,
                material,
                teacher_state,
                strategy,
                on_chunk,
            )
        else:
            explanation = teacher.explain(
                kp,
                material,
                teacher_state,
                strategy,
            )
            on_chunk(explanation.text)
        text = explanation.text
    except Exception:
        text = ""

    failed = incomplete(text)
    if failed:
        text = "讲解未完成，可重试本段。\n\n" + fallback_reading(kp, material)
        if not chunks:
            on_chunk(text)

    message = AIMessage(
        content=text,
        response_metadata={
            "meta": {
                "kind": "explain",
                "incomplete": failed,
                "node": "explain_kp",
                "kp_id": state.get("kp_id"),
                "segment_index": index,
                "segment_id": segment.get("segment_id"),
                "strategy": strategy,
                "visibility": "student",
            }
        },
    )

    return {
        "messages": [message],
        "last_node": "explain_kp",
        "review_timeout": False,
        "explain_done": is_last_segment and not failed,
        "explain_segments": segments,
    }


def worked_example(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    event: dict[str, Any] | None = None,
) -> Command:
    """interrupt 出 1 道例题；提交/跳过后才给解答；只收输入，不判分。

    - submit   → example_grade
    - skip     → example_solution（直接展示解答）
    - question → student_turn（last_node="worked_example"）
    - 没有例题 → practice
    """
    _ = ctx

    # 重讲轮次（cycle>0）里例题已经做过：跳回例题只会重复旧题，直接进入练习。
    if int(state.get("cycle", 0) or 0) > 0:
        return Command(
            goto="practice",
            update={
                "submission": None,
                "example_result": None,
                "current_item_version_id": None,
            },
        )

    context_pack = state.get("context_pack", {}) or {}
    kp_id = _state_int(state, "kp_id")
    candidates = context_pack.get("examples") or []
    if not candidates:
        candidates = repos.items.approved_for_kp(
            kp_id, purpose=ItemPurpose.EXAMPLE
        ) or []
    candidates = _approved_candidates(repos, candidates, purpose=ItemPurpose.EXAMPLE)

    version_ids: list[int] = []
    for item in candidates:
        version_id = item.get("item_version_id")
        if version_id is None:
            continue
        version_id = int(version_id)
        if version_id not in version_ids:
            version_ids.append(version_id)

    if not version_ids:
        return Command(
            goto="practice",
            update={"submission": None, "example_result": None},
        )

    current_version_id = state.get("current_item_version_id")
    current_version_id = (
        int(current_version_id) if current_version_id is not None else None
    )
    reused = current_version_id in version_ids
    version_id = int(current_version_id) if reused else version_ids[0]

    item = repos.items.by_version_id(version_id)
    if item is None:
        return Command(
            goto="practice",
            update={"submission": None, "example_result": None},
        )

    if event is not None:
        event_type = get_event_type(event)
        if event_type is EventType.CONTINUE:
            event = None
            event_type = None
    else:
        event_type = None

    # interrupt 前先把题号写入 checkpoint；下一轮进入 state 已有题号再 interrupt。
    if event is None and current_version_id != version_id:
        return Command(
            goto="worked_example",
            update={
                "current_item_version_id": version_id,
                "submission": None,
                "example_result": None,
            },
        )

    payload = {
        "type": "example_question",
        "q_id": version_id,
        "item_id": item.get("item_id"),
        "stem": item.get("stem", ""),
        "answer_type": int(item.get("answer_type", 3)),
        "fields": _fields_from_spec(item.get("answer_spec")),
    }

    if event is None:
        event = interrupt(payload)
    if not isinstance(event, dict):
        raise ValueError("worked_example 的 resume 值必须是 dict")

    event_type = get_event_type(event)

    if event_type is EventType.SUBMIT:
        return Command(
            goto="example_grade",
            update={
                "current_item_version_id": version_id,
                "submission": event,
                "example_result": None,
            },
        )

    if event_type is EventType.SKIP:
        return Command(
            goto="example_solution",
            update={
                "current_item_version_id": version_id,
                "submission": None,
                "example_result": None,
            },
        )

    if event_type is EventType.QUESTION:
        text = str(event.get("text", "")).strip()
        if not text:
            raise ValueError("question 事件缺少 text")
        return Command(
            goto="student_turn",
            update={
                "current_item_version_id": version_id,
                "last_node": "worked_example",
                "pending_question": text,
                "example_result": None,
            },
        )

    raise ValueError(f"worked_example 不接受 event.type={event_type!r}")


def example_grade(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    grader: Grader,
) -> Command:
    """对例题提交调用 grader；只写 example_result，不写 answer/kp_progress。"""
    item_version_id = _state_int(state, "current_item_version_id")
    item = repos.items.by_version_id(item_version_id)
    if item is None:
        raise RuntimeError(f"example item_version 不存在：{item_version_id}")

    submission = state.get("submission")
    if not isinstance(submission, dict):
        return Command(
            goto="example_solution",
            update={"example_result": None},
        )

    answer = submission.get("answer", submission.get("submitted"))
    submitted = (
        answer
        if isinstance(answer, str)
        else json.dumps(answer, ensure_ascii=False, sort_keys=True)
    )

    result = _grade_with_retry(
        grader,
        item,
        submitted,
        failure_prefix="例题自检暂时不可用",
        trace_id=ctx.trace_id,
    )

    return Command(
        goto="example_solution",
        update={
            "example_result": {
                "item_version_id": item_version_id,
                "verdict": int(result.verdict),
                "score": result.score,
                "detail": result.detail or "",
            }
        },
    )


def _example_solution_text(item: dict[str, Any]) -> str:
    """把 item 的解答字段拼成可展示文本；只在 example_solution 使用。"""
    parts: list[str] = []

    steps = item.get("solution_steps")
    if isinstance(steps, str):
        try:
            steps = json.loads(steps)
        except json.JSONDecodeError:
            steps = [steps]
    if isinstance(steps, list):
        lines = [
            f"{index + 1}. {step}"
            for index, step in enumerate(steps)
            if step is not None and str(step).strip()
        ]
        if lines:
            parts.append("解题步骤：\n" + "\n".join(lines))

    explanation = item.get("explanation")
    if explanation:
        parts.append(str(explanation))

    answer = item.get("answer")
    if answer:
        parts.append(f"参考答案：{answer}")

    return "\n\n".join(parts) or "这道例题的解答暂时不可用。"


def example_solution(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
) -> Command:
    """展示例题解答/对照讲解；提交或跳过后才进入；不计 mastery。"""
    _ = ctx
    item_version_id = state.get("current_item_version_id")

    item = (
        repos.items.by_version_id(int(item_version_id))
        if item_version_id is not None
        else None
    )
    text = _example_solution_text(item or {})
    result = state.get("example_result")
    if isinstance(result, dict) and result.get("detail"):
        text = f"{result['detail']}\n\n{text}"

    message = AIMessage(
        content=text,
        response_metadata={
            "meta": {
                "kind": "solution",
                "node": "example_solution",
                "item_version_id": item_version_id,
                "visibility": "student",
            }
        },
    )
    return Command(
        goto="practice",
        update={
            "messages": [message],
            "submission": None,
            "example_result": None,
            "current_item_version_id": None,
        },
    )


def practice(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    event: dict[str, Any] | None = None,
    teacher: Teacher | None = None,
) -> Command:
    """interrupt 出练习题；resume 收 answer / question / hint。

    - 第一次进入：选一道当前 KP 的 approved practice；interrupt 重跑时复用
      current_item_version_id，不能重新随机选题。
    - submit   → grade
    - question → student_turn（last_node="practice"）
    - hint     → practice（hint_level+1，生成分级提示写入 hint_text，重新 interrupt）
    - 作答前不写 answer/mastery。提示文本不泄漏答案数值/容差。
    """

    student_id = _state_int(state, "student_id")
    kp_id = _state_int(state, "kp_id")
    cycle = int(state.get("cycle", 0) or 0)

    # 1. 当前 KP 的练习候选：优先用 prepare 已经过滤过的 practice_items。
    context_pack = state.get("context_pack", {}) or {}
    candidates = context_pack.get("practice_items") or []
    if not candidates:
        candidates = repos.items.approved_for_kp(
            kp_id, purpose=ItemPurpose.PRACTICE
        ) or []
    candidates = _approved_candidates(repos, candidates, purpose=ItemPurpose.PRACTICE)

    # 只保留有 item_version_id 的候选，并去重。
    version_ids: list[int] = []
    for item in candidates:
        version_id = item.get("item_version_id")
        if version_id is None:
            continue
        version_id = int(version_id)
        if version_id not in version_ids:
            version_ids.append(version_id)

    if not version_ids:
        # 没有题：explanation_only 讲完即可通过，不做题训练。
        if int(state.get("assessment_mode", AssessmentMode.EVIDENCE)) == int(
            AssessmentMode.EXPLANATION_ONLY
        ):
            return Command(
                goto="finish_kp",
                update={
                    "kp_outcome": int(KPStatus.PASSED),
                    "last_feedback": "这个 KP 没有练习题，讲完即可通过。",
                    "submission": None,
                },
            )
        # 非 explanation_only 却没有题，属于数据异常；先回 summary 保持 current。
        return Command(
            goto="summary",
            update={
                "last_feedback": "这个 KP 暂时没有可用练习题，先进入本节总结。",
                "submission": None,
            },
        )

    current_version_id = state.get("current_item_version_id")
    current_version_id = (
        int(current_version_id) if current_version_id is not None else None
    )

    # 2. 防重入：如果已有当前题且仍在候选里，直接复用，不重新选。
    reused = current_version_id in version_ids
    if reused:
        version_id = int(current_version_id)
    else:
        # 待判答案不算真正作答：同一 cycle 仍可再次选中，不永久消费题目。
        current_rows = _practice_rows(repos, student_id, kp_id, cycle)
        attempted = {int(row["item_version_id"]) for row in current_rows}
        consumed = {
            int(row["item_version_id"])
            for row in current_rows
            if not _is_pending_grade(row)
        }
        chosen: int | None = None
        if cycle > 0:
            # 重讲轮次优先做学生从未见过的题；没有新题时再沿用本轮未做题。
            attempted_any = {
                int(row["item_version_id"])
                for row in _practice_rows(repos, student_id, kp_id)
            }
            chosen = next(
                (value for value in version_ids if value not in attempted_any),
                None,
            )
        if chosen is None:
            # 先出本轮未作答的新题，避免待判题抢占正常进度。
            chosen = next(
                (value for value in version_ids if value not in attempted),
                None,
            )
        if chosen is None:
            # 本轮题都做过时，优先再次给出待判题；已判分的题最后兜底复用。
            chosen = next(
                (value for value in version_ids if value not in consumed),
                version_ids[0],
            )
        version_id = chosen

    item = repos.items.by_version_id(version_id)
    if item is None:
        raise RuntimeError(f"practice item_version 不存在：{version_id}")

    # 新题重置提示和 attempt；复用的题保留当前提示等级。
    if reused:
        attempt_no = int(state.get("answer_attempt", 1) or 1)
        hint_level = int(state.get("hint_level", 0) or 0)
    else:
        attempt_no = 1
        hint_level = 0

    # 3. hint 事件只加提示并重新 interrupt；不提交答案。
    #    LangGraph resume 时节点会从头重跑，resume 值从下面的 interrupt() 返回，
    #    所以直接传参（单测）和 interrupt 返回（图运行）两条路径都走 hint_command()。
    def hint_command() -> Command:
        new_hint_level = hint_level + 1
        kp = context_pack.get("kp", {}) or {}
        material = {
            "subject": context_pack.get("subject", {}),
            "kp": kp,
            "blocks": context_pack.get("blocks", []),
            "equations": context_pack.get("equations", []),
            "visuals": context_pack.get("visuals", []),
            "weak_kps": context_pack.get("weak_kps", []),
        }
        hint_text = generate_hint(
            item=item,
            kp=kp,
            material=material,
            state=dict(state),
            hint_level=new_hint_level,
            teacher=teacher,
            trace_id=ctx.trace_id,
        )
        if repos.events is not None:
            tenant_id = state.get("tenant_id")
            if tenant_id is not None:
                repos.events.log(
                    tenant_id=int(tenant_id),
                    student_id=student_id,
                    lesson_session_id=int(
                        state.get("lesson_session_id") or ctx.lesson_session_id or 0
                    ),
                    client_event_id=(
                        f"hint:{ctx.thread_id}:{version_id}:{attempt_no}:{new_hint_level}"
                    ),
                    name=int(EventName.HINT_USED),
                    props=json.dumps(
                        {
                            "item_version_id": version_id,
                            "kp_id": kp_id,
                            "hint_level": new_hint_level,
                        },
                        ensure_ascii=False,
                    ),
                    source=2,
                    trace_id=ctx.trace_id,
                    created_at=int(time.time() * 1000),
                )
        return Command(
            goto="practice",
            update={
                "current_item_version_id": version_id,
                "answer_attempt": attempt_no,
                "hint_level": new_hint_level,
                "hint_text": hint_text,
                "submission": None,
                "last_feedback": None,
                "last_submission": None,
            },
        )

    event_type = get_event_type(event) if event is not None else None
    if event_type is EventType.HINT:
        return hint_command()

    # student_turn 的 continue 回到 practice：重新出同一题。
    if event_type is EventType.CONTINUE:
        event = None
        event_type = None

    # interrupt 前先把题号写入 checkpoint；下一轮进入 state 已有题号再 interrupt。
    if event is None and current_version_id != version_id:
        return Command(
            goto="practice",
            update={
                "current_item_version_id": version_id,
                "answer_attempt": attempt_no,
                "hint_level": hint_level,
                "hint_text": state.get("hint_text") if hint_level > 0 else None,
                "submission": None,
            },
        )

    hint: str | None = None
    if hint_level > 0:
        stored_hint = state.get("hint_text")
        if isinstance(stored_hint, str) and stored_hint.strip():
            hint = stored_hint
        else:
            # 兼容旧 checkpoint（只有 hint_level、没有 hint_text）：确定性兜底，不调 LLM。
            hint = fallback_hint(item, hint_level, context_pack.get("kp", {}) or {})

    payload = {
        "type": "practice_question",
        "q_id": version_id,
        "item_id": item.get("item_id"),
        "stem": item.get("stem", ""),
        "answer_type": int(item.get("answer_type", 3)),
        "fields": _fields_from_spec(item.get("answer_spec")),
        "index": version_ids.index(version_id) + 1,
        "total": len(version_ids),
        "hint_level": hint_level,
        "hint": hint,
    }

    if event is None:
        event = interrupt(payload)
    if not isinstance(event, dict):
        raise ValueError("practice 的 resume 值必须是 dict")

    event_type = get_event_type(event)
    if event_type is EventType.HINT:
        return hint_command()
    if event_type is EventType.SUBMIT:
        return Command(
            goto="grade",
            update={
                "current_item_version_id": version_id,
                "answer_attempt": attempt_no,
                "hint_level": hint_level,
                "submission": event,
                "last_feedback": None,
                "last_submission": None,
            },
        )

    if event_type is EventType.QUESTION:
        text = str(event.get("text", "")).strip()
        if not text:
            raise ValueError("question 事件缺少 text")
        return Command(
            goto="student_turn",
            update={
                "current_item_version_id": version_id,
                "answer_attempt": attempt_no,
                "hint_level": hint_level,
                "last_node": "practice",
                "asked_item_id": version_id,
                "pending_question": text,
                "last_feedback": None,
                "last_submission": None,
            },
        )

    raise ValueError(f"practice 不接受 event.type={event_type!r}")


def grade(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    grader: Grader,
    event: dict[str, Any],
    now_ms: int,
    teacher: Teacher | None = None,
) -> dict[str, Any]:
    """practice 专用判分；写 answer，更新 kp_progress；生成 feedback 内容。

    只把首次作答（attempt_no=1、source=practice）计入 evidence。
    partial 按 wrong 计；needs_judge 不计 evidence。
    """
    student_id = _state_int(state, "student_id")
    tenant_id = _state_int(state, "tenant_id")
    lesson_session_id = _state_int(state, "lesson_session_id")
    kp_id = _state_int(state, "kp_id")
    item_version_id = _state_int(state, "current_item_version_id")

    cycle = int(state.get("cycle", 0) or 0)
    attempt_no = int(state.get("answer_attempt", 1) or 1)
    strategy = int(state.get("strategy", 0) or 0)

    # practice 的 interrupt 结果应已写入 state.submission；event 作为兜底。
    submission = state.get("submission") or event
    if not isinstance(submission, dict):
        raise ValueError("grade 需要 state['submission'] 或 event 为 dict")

    item = repos.items.by_version_id(item_version_id)
    if item is None:
        raise RuntimeError(f"item_version 不存在：{item_version_id}")

    answer = submission.get("answer", submission.get("submitted"))
    if isinstance(answer, str):
        submitted = answer
    else:
        submitted = json.dumps(answer, ensure_ascii=False, sort_keys=True)

    submission_id = _submission_id(
        ctx.thread_id,
        item_version_id,
        cycle,
        attempt_no,
        int(AnswerSource.PRACTICE),
    )

    # Never infer independence from answer length, formula syntax or an omitted unit.
    hint_level = int(state.get("hint_level") or 0)
    asked = state.get("asked_item_id") == item_version_id
    previously_answered = attempt_no == 1 and cycle == 0 and any(
        row.get("item_version_id") == item_version_id
        and row.get("source") in (AnswerSource.PRACTICE, AnswerSource.DIAGNOSTIC)
        and row.get("submission_id") != submission_id
        for row in repos.answers.list_for_kp(student_id, kp_id)
    )
    support = practice_support(
        attempt_no, cycle, hint_level, asked=asked, previously_answered=previously_answered
    )

    def feedback_for(verdict_value: int, detail_text: str) -> str:
        if verdict_value in _PENDING_GRADE_VERDICTS:
            return "这道题暂时无法自动判定，先记录你的答案，继续下一步。"
        if detail_text:
            return detail_text
        if verdict_value == int(Verdict.CORRECT):
            return "答对了，继续下一题。"
        return "这次还没完全正确，我们看一下关键步骤。"

    def answer_update(
        verdict_value: int,
        level_value: float,
        evidence_value: int,
        feedback_text: str,
        *,
        diagnosis_value: Any = None,
    ) -> dict[str, Any]:
        return {
            "last_verdict": {
                "verdict": verdict_value,
                "level": level_value,
                "evidence_n": evidence_value,
                "support": support,
                "submission_id": submission_id,
                "diagnosis": diagnosis_value,
            },
            "asked_item_id": None,
            "last_feedback": str(feedback_text),
            "last_submission": submission,
            "last_node": "grade",
            "submission": None,
        }

    # 幂等保存：同一 submission_id 已有记录（含待判）时复用首次写入，
    # 不重复调用 grader、不覆盖 verdict/score、不产生重复待判记录。
    getter = getattr(repos.answers, "get_by_submission_id", None)
    existing = getter(submission_id) if callable(getter) else None
    if existing is not None:
        stored_verdict = _answer_verdict(existing)
        if stored_verdict is None:
            stored_verdict = int(Verdict.NOT_GRADED)
        _correct, _wrong, stored_evidence_n, stored_level = (
            _projection_from_first_attempts(repos, student_id, kp_id, cycle)
        )
        return answer_update(
            stored_verdict,
            stored_level,
            stored_evidence_n,
            feedback_for(stored_verdict, ""),
        )

    # Grader 抛错/needs_judge 时重试一次，仍失败按 needs_judge 记录，不计 evidence。
    result = _grade_with_retry(
        grader,
        item,
        submitted,
        failure_prefix="判分服务暂时不可用",
        trace_id=ctx.trace_id,
    )

    verdict = int(result.verdict)
    score = result.score
    detail = result.detail or ""

    answer_payload = {
        "submission_id": submission_id,
        "tenant_id": tenant_id,
        "student_id": student_id,
        "lesson_session_id": lesson_session_id,
        "item_version_id": item_version_id,
        "cycle": cycle,
        "attempt_no": attempt_no,
        "strategy": strategy,
        "submitted": submitted,
        "verdict": verdict,
        "score": score,
        "source": int(AnswerSource.PRACTICE),
        "time_s": float(submission.get("think_s") or 0),
        "trace_id": ctx.trace_id,
        "created_at": now_ms,
    }
    event_payload = {
        "tenant_id": tenant_id,
        "student_id": student_id,
        "lesson_session_id": lesson_session_id,
        "client_event_id": submission_id,
        "name": int(EventName.ANSWER_SUBMITTED),
        "props": json.dumps(
            {
                "item_version_id": item_version_id,
                "kp_id": kp_id,
                "verdict": verdict,
                "score": score,
                "support": support,
                "asked": asked,
                "hint_level": hint_level,
                "source": int(AnswerSource.PRACTICE),
            },
            ensure_ascii=False,
        ),
        "source": 2,
        "trace_id": ctx.trace_id,
        "created_at": now_ms,
    }

    steps = getattr(repos, "steps", None)
    stored_override = False
    if steps is not None and hasattr(steps, "commit_practice_answer"):
        # 单事务：answer + kp_progress 重算 + event。
        progress = steps.commit_practice_answer(
            answer=answer_payload, kp_id=kp_id, event=event_payload
        )
        correct_n = int(progress.get("correct_n", 0))
        wrong_n = int(progress.get("wrong_n", 0))
        evidence_n = int(progress.get("evidence_n", 0))
        level = float(progress.get("level", 0.0) or 0.0)
        stored = progress.get("stored")
        if isinstance(stored, dict):
            # 自然键冲突等并发/历史情形：首次写入为准。
            stored_verdict = _answer_verdict(stored)
            if stored_verdict is not None:
                if stored_verdict != verdict:
                    detail = ""
                verdict = stored_verdict
                score = stored.get("score")
                stored_override = True
    else:
        repos.answers.insert(
            submission_id=submission_id,
            tenant_id=tenant_id,
            student_id=student_id,
            lesson_session_id=lesson_session_id,
            item_version_id=item_version_id,
            cycle=cycle,
            attempt_no=attempt_no,
            strategy=strategy,
            submitted=submitted,
            verdict=verdict,
            score=score,
            source=int(AnswerSource.PRACTICE),
            time_s=float(submission.get("think_s") or 0),
            trace_id=ctx.trace_id,
            created_at=now_ms,
        )
        if repos.events is not None:
            repos.events.log(
                tenant_id=tenant_id,
                student_id=student_id,
                lesson_session_id=lesson_session_id,
                client_event_id=submission_id,
                name=int(EventName.ANSWER_SUBMITTED),
                props=event_payload["props"],
                source=2,
                trace_id=ctx.trace_id,
                created_at=now_ms,
            )

        # kp_progress 是投影：从首次作答重算，不信任增量。
        correct_n, wrong_n, evidence_n, level = _projection_from_first_attempts(
            repos, student_id, kp_id, cycle
        )

        progress_fields: dict[str, Any] = {
            "cycle": cycle,
            "strategy": strategy,
            "correct_n": correct_n,
            "wrong_n": wrong_n,
            "evidence_n": evidence_n,
            "level": level,
            "updated_at": now_ms,
        }
        if item.get("item_id") is not None:
            progress_fields["current_item_id"] = item["item_id"]
        repos.progress.upsert(student_id, kp_id, **progress_fields)

    feedback = ""
    if verdict in _PENDING_GRADE_VERDICTS:
        feedback = feedback_for(verdict, "")
    elif teacher is not None and not stored_override:
        try:
            feedback = teacher.feedback(
                item, submitted, result, trace_id=ctx.trace_id
            )
        except TypeError:
            # 兼容只接受 3 个参数的测试替身/旧实现。
            try:
                feedback = teacher.feedback(item, submitted, result)
            except Exception:
                feedback = ""
        except Exception:
            feedback = ""
    if not feedback:
        feedback = feedback_for(verdict, detail)

    diagnosis = getattr(feedback, "diagnosis", None)
    if verdict not in (Verdict.INCORRECT, Verdict.PARTIAL):
        diagnosis = None
    return answer_update(verdict, level, evidence_n, feedback, diagnosis_value=diagnosis)


def _sync_regrade(state: TeachingState, repos: Repos) -> dict[str, Any]:
    """A regrade can complete while LangGraph is paused on a feedback interrupt."""
    lv = state.get("last_verdict") or {}
    if state.get("last_node") != "grade" or not lv.get("submission_id"):
        return {}
    student_id, kp_id = state["student_id"], state["kp_id"]
    progress = repos.progress.get(student_id, kp_id)
    if not progress or progress["cycle"] != state.get("cycle", 0):
        return {}
    current = dict(lv, level=progress["level"], evidence_n=progress["evidence_n"])
    update = {"last_verdict": current}
    if _is_pending_grade(lv):
        for row in repos.answers.lesson_regrades(student_id, state["lesson_session_id"]):
            if row["submission_id"] == lv["submission_id"] and row["finished_at"] is not None:
                current["verdict"] = row["verdict"]
                update["last_feedback"] = row["feedback"]
                break
    return update


def student_turn(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    event: dict[str, Any] | None = None,
) -> Command:
    """共享追问/反馈闸门：等学生 continue / question / retry，并路由到下一节点。

    - pending_question 已存在：先交给 followup_agent，不再 interrupt。
    - question → followup_agent；回答后按 last_node 回原阶段：
        review/worked_example/practice → 原节点重新 interrupt 当前题；
        explain_kp/grade/review_feedback/其它 → student_turn 闸门。
    - retry → 仅 practice 的 grade feedback 允许（review_feedback 不提供 retry）。
    - continue → 按 last_node 决定：
        review → review
        explain_kp → 下一段 / worked_example
        worked_example → worked_example
        practice → practice
        review_feedback → 还有复习题 review；否则 review_end
        grade → decide
    """
    _ = repos
    _ = ctx

    # 已经在等一个问题的回答：先回答，避免重复 interrupt。
    if state.get("pending_question"):
        return Command(goto="followup_agent")

    last_node = state.get("last_node")
    attempt_no = int(state.get("answer_attempt", 1) or 1)
    options = ["continue", "question"]
    if last_node == "grade" and attempt_no < MAX_ATTEMPTS:
        options.append("retry")

    payload = {
        "type": "student_turn",
        "last_node": last_node,
        "options": options,
    }
    if event is None:
        event = interrupt(payload)
    if not isinstance(event, dict):
        raise ValueError("student_turn 的 resume 值必须是 dict")

    event_type = get_event_type(event)
    synced = _sync_regrade(state, repos)

    if last_node == "explain_kp" and event_type is EventType.QUESTION and event.get("retry_segment"):
        return Command(goto="explain_kp", update={**synced, "explain_done": False})

    if event_type is EventType.QUESTION:
        text = str(event.get("text", "")).strip()
        if not text:
            raise ValueError("question 事件缺少 text")
        return Command(
            goto="followup_agent",
            update={**synced, "pending_question": text},
        )

    if event_type is EventType.SKIP:
        if last_node != "explain_kp":
            raise ValueError("只有 explain_kp 闸门允许 skip（例题由 worked_example 处理）")
        segments = state.get("explain_segments") or []
        return Command(
            goto="worked_example",
            update={
                "explain_done": True,
                "explain_index": len(segments),
                "pending_question": None,
            },
        )

    if event_type is EventType.RETRY:
        if last_node != "grade" or attempt_no >= MAX_ATTEMPTS:
            raise ValueError("只有 grade feedback 且未超过 MAX_ATTEMPTS 才允许 retry")
        return Command(
            goto="practice",
            update={
                "answer_attempt": int(state.get("answer_attempt", 1) or 1) + 1,
                "hint_level": 0,
                "hint_text": None,
                "submission": None,
                "pending_question": None,
                "last_feedback": None,
                "last_submission": None,
            },
        )

    if event_type is EventType.CONTINUE:
        if last_node == "explain_kp":
            segments = state.get("explain_segments") or []
            next_index = int(state.get("explain_index", 0) or 0) + 1
            if next_index < len(segments):
                return Command(
                    goto="explain_kp",
                    update={
                        "explain_index": next_index,
                        "explain_done": False,
                        "pending_question": None,
                    },
                )
            return Command(
                goto="worked_example",
                update={
                    "explain_done": True,
                    "pending_question": None,
                },
            )

        if last_node == "review_feedback":
            review_items = state.get("review_items") or []
            next_index = int(state.get("review_index", 0) or 0)
            has_more = (
                not state.get("review_done", False)
                and next_index < len(review_items)
            )
            update: dict[str, Any] = {
                "pending_question": None,
                "review_result": None,
                "last_submission": None,
                # 反馈门结束后不再指向已判过的复习题，避免后续 explain 阶段追问
                # 时 followup_agent 把旧 review item 注入为 current_item。
                "current_item_version_id": None,
            }
            if has_more:
                return Command(goto="review", update=update)
            update["review_done"] = True
            return Command(goto="review_end", update=update)

        target = {
            "review": "review",
            "worked_example": "worked_example",
            "practice": "practice",
            "grade": "decide",
        }.get(str(last_node))
        if target is None:
            return Command(
                goto="summary",
                update={
                    "last_feedback": "没有可继续的教学阶段，先进入本节总结。",
                    "pending_question": None,
                },
            )
        return Command(
            goto=target,
            update={**synced, "pending_question": None},
        )

    raise ValueError(f"student_turn 不接受 event.type={event_type!r}")


def followup_agent(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    teacher: Teacher,
    event: dict[str, Any] | None = None,
) -> Command:
    """回答学生追问；按 last_node 判断可见性；不改 verdict/mastery。

    - last_node 不在 AFTER_FEEDBACK_NODES：before_answer，不能讲答案/完整解法。
    - last_node in {grade, review_feedback}：after_feedback，可以讲错因。
    - 流式输出 followup_chunk；最终写 AIMessage 并清空 pending_question。
    - 落点：last_node 为 review/worked_example/practice 时回原节点重新 interrupt
      同一题；其余（explain_kp/grade/review_feedback/None/未知）回 student_turn 闸门。
    """
    _ = repos

    last_node = state.get("last_node")
    return_node = _followup_return_node(last_node)

    question = str(state.get("pending_question") or "").strip()
    if not question and isinstance(event, dict):
        question = str(event.get("text") or "").strip()
    if not question:
        return Command(
            goto=return_node,
            update={"pending_question": None},
        )

    context_pack = state.get("context_pack", {}) or {}
    kp = context_pack.get("kp", {}) or {}

    writer = None
    try:
        writer = get_stream_writer()
    except Exception:
        writer = None

    chunks: list[str] = []

    def on_chunk(text: str) -> None:
        if not text:
            return
        chunks.append(text)
        if writer is not None:
            try:
                writer(
                    {
                        "type": "followup_chunk",
                        "node": "followup_agent",
                        "last_node": last_node,
                        "text": text,
                    }
                )
            except Exception:
                pass

    teacher_state = dict(state)
    teacher_state["trace_id"] = ctx.trace_id
    version_id = state.get("current_item_version_id")
    if version_id is not None:
        current_item = repos.items.by_version_id(int(version_id))
        if current_item is not None:
            teacher_state["current_item"] = _public_item(current_item)
    segments = state.get("explain_segments") or []
    index = int(state.get("explain_index", 0) or 0)
    if 0 <= index < len(segments):
        teacher_state["current_segment"] = segments[index]

    try:
        stream_fn = getattr(teacher, "answer_stream", None)
        if callable(stream_fn):
            text = stream_fn(
                question,
                kp,
                context_pack,
                teacher_state,
                on_chunk,
            ) or ""
        else:
            text = teacher.answer(
                question,
                kp,
                context_pack,
                teacher_state,
            ) or ""
            on_chunk(text)
    except Exception:
        text = ""

    failed = incomplete(text)
    if failed:
        text = "回答未完成，老师暂时没法回答。可重新发送这个问题。"
        if last_node == "explain_kp":
            material = {**context_pack, "segment": teacher_state.get("current_segment")}
            text += "\n\n" + fallback_reading(kp, material)
        if not chunks:
            on_chunk(text)

    message = AIMessage(
        content=text,
        response_metadata={
            "meta": {
                "kind": "followup",
                "incomplete": failed,
                "node": "followup_agent",
                "last_node": last_node,
                "visibility": "student",
                "before_answer": last_node not in AFTER_FEEDBACK_NODES,
            }
        },
    )
    update = {"messages": [message], "pending_question": None}
    if failed:
        return Command(goto=return_node, update=update)
    previous = state.get("last_verdict") or {}
    candidate = previous.get("diagnosis") or {}
    if last_node == "grade" and candidate.get("status") in ("candidate", "discussed", "revised"):
        revision = getattr(text, "diagnosis", None)
        if not revision and candidate.get("status") != "candidate":
            return Command(goto=return_node, update=update)
        # A follow-up may challenge the hypothesis. It is never evidence of a new answer.
        update["last_verdict"] = {
            **previous,
            "diagnosis": revision or {**candidate, "status": "discussed"},
        }
    return Command(goto=return_node, update=update)


def _remaining_practice_versions(
    state: TeachingState,
    repos: Repos,
    student_id: int,
    kp_id: int,
    cycle: int,
) -> list[int]:
    """当前 KP/cycle 还没做过的 practice item_version_id。"""
    context_pack = state.get("context_pack", {}) or {}
    candidates = context_pack.get("practice_items") or []
    if not candidates:
        candidates = repos.items.approved_for_kp(
            kp_id, purpose=ItemPurpose.PRACTICE
        ) or []

    versions: list[int] = []
    for item in candidates:
        if item.get("item_version_id") is not None:
            version = int(item["item_version_id"])
            if version not in versions:
                versions.append(version)

    # 待判行在本 cycle 仍算已提交，避免失败循环重出同一题；
    # 待判题可通过反馈门 retry、下节课 practice 选题或 T08 原提交重判找回。
    answered = {
        int(row["item_version_id"])
        for row in _practice_rows(repos, student_id, kp_id, cycle)
    }
    return [version for version in versions if version not in answered]


def decide(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    now_ms: int,
) -> Command:
    """纯代码路由：下一题 / 重讲 / finish_kp / summary；不调用 LLM。"""
    _ = ctx

    # 1. 时间优先：到点直接结束本节，不继续做题或重讲。
    if not time_check(state, now_ms=now_ms):
        return Command(goto="summary")

    kp_id = _state_int(state, "kp_id")
    student_id = _state_int(state, "student_id")
    cycle = int(state.get("cycle", 0) or 0)
    strategy = int(state.get("strategy", 0) or 0)

    # 2. explanation_only：讲完即通过，level 不计。
    if int(state.get("assessment_mode", AssessmentMode.EVIDENCE)) == int(
        AssessmentMode.EXPLANATION_ONLY
    ):
        return Command(
            goto="finish_kp",
            update={"kp_outcome": int(KPStatus.PASSED)},
        )

    verdict_data = state.get("last_verdict") or {}
    verdict = int(verdict_data.get("verdict", Verdict.NOT_GRADED))
    level = float(verdict_data.get("level", 0.0) or 0.0)
    evidence_n = int(verdict_data.get("evidence_n", 0) or 0)
    threshold = float(state.get("threshold", 0.8) or 0.8)
    min_evidence = int(state.get("min_evidence", 0) or 0)

    remaining = _remaining_practice_versions(
        state, repos, student_id, kp_id, cycle
    )
    has_remaining = bool(remaining)
    # 当前 cycle 有未判定作答时，不因未定结果重讲（cycle+1）或放弃；
    # 保留 current 等重判后再决定（T08 按原 submission 重判）。
    has_pending = any(
        _is_pending_grade(row)
        for row in _practice_rows(repos, student_id, kp_id, cycle)
    )

    def go_keep_current_for_pending() -> Command:
        return Command(
            goto="summary",
            update={
                "last_feedback": "还有待判作答，先保留当前知识点，等判分恢复后再继续。"
            },
        )

    def go_next_practice() -> Command:
        """进入下一题：清掉当前题，practice 会重新选题。"""
        return Command(
            goto="practice",
            update={
                "current_item_version_id": None,
                "answer_attempt": 1,
                "hint_level": 0,
                "hint_text": None,
                "submission": None,
                "pending_question": None,
                "last_verdict": None,
            },
        )

    def go_replan() -> Command | None:
        """换讲法重讲；cycle/strategy 都还有下一档才返回 Command。"""
        next_strategy = NEXT_STRATEGY.get(strategy)
        if next_strategy is None or cycle % ROUND_SIZE >= MAX_CYCLES:
            return None
        # 投影及时写入新 cycle/strategy，跨 lesson 恢复时 prepare 才能读到。
        if repos.progress is not None:
            repos.progress.upsert(
                student_id,
                kp_id,
                cycle=cycle + 1,
                strategy=next_strategy,
                correct_n=0,
                wrong_n=0,
                evidence_n=0,
                level=0.0,
                updated_at=now_ms,
            )
        return Command(
            goto="prepare",
            update={
                "strategy": next_strategy,
                "cycle": cycle + 1,
                "current_item_version_id": None,
                "answer_attempt": 1,
                "hint_level": 0,
                "hint_text": None,
                "submission": None,
                "pending_question": None,
                "last_verdict": None,
            },
        )

    def go_abandoned() -> Command:
        return Command(
            goto="finish_kp",
            update={"kp_outcome": int(KPStatus.ABANDONED)},
        )

    # 3. 判不了：不计 evidence，不 abandon；有题就下一题，没题就 summary 保持 current。
    if verdict in (Verdict.NEEDS_JUDGE, Verdict.ERROR):
        if has_remaining:
            return go_next_practice()
        return Command(
            goto="summary",
            update={"last_feedback": "这道题暂时无法判分，先进入本节总结。"},
        )

    # 4. 答对且达到掌握阈值 → finish_kp(passed)。
    if verdict == Verdict.CORRECT:
        if level >= threshold and evidence_n >= min_evidence:
            return Command(
                goto="finish_kp",
                update={"kp_outcome": int(KPStatus.PASSED)},
            )
        if has_remaining:
            return go_next_practice()
        if has_pending:
            return go_keep_current_for_pending()
        replan = go_replan()
        if replan is not None:
            return replan
        return go_abandoned()

    # 5. 答错 / partial：还有题先做下一题；否则换讲法；都不行才 abandon。
    if has_remaining:
        return go_next_practice()
    if has_pending:
        return go_keep_current_for_pending()
    replan = go_replan()
    if replan is not None:
        return replan
    return go_abandoned()


def finish_kp(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    now_ms: int,
) -> Command:
    """标记 KP passed/abandoned；写 strategy_effect；清当前 KP 的 plan。"""
    _ = ctx

    student_id = _state_int(state, "student_id")
    tenant_id = _state_int(state, "tenant_id")
    chapter_id = _state_int(state, "chapter_id")
    kp_id = _state_int(state, "kp_id")
    outcome = state.get("kp_outcome")
    if outcome not in (int(KPStatus.PASSED), int(KPStatus.ABANDONED)):
        raise ValueError("finish_kp 需要 kp_outcome=PASSED/ABANDONED")

    status = KPStatus(int(outcome))
    repos.progress.mark(student_id, kp_id, status)

    # 最小 strategy_effect 记忆：记录这个 KP 用哪种讲法、结果如何。
    strategy = int(state.get("strategy", 0) or 0)
    cycle = int(state.get("cycle", 0) or 0)
    repos.memory.upsert(
        tenant_id=tenant_id,
        student_id=student_id,
        chapter_id=chapter_id,
        kp_id=kp_id,
        kind=int(MemoryKind.STRATEGY_EFFECT),
        memory_key=f"strategy_effect:{kp_id}:{strategy}",
        content=f"kp={kp_id} strategy={strategy} outcome={status.name}",
        structured=json.dumps(
            {
                "kp_id": kp_id,
                "strategy": strategy,
                "cycle": cycle,
                "outcome": status.name,
            },
            ensure_ascii=False,
        ),
        confidence=0.5,
        evidence_count=1,
        source=int(MemorySource.OBSERVED),
        status=int(MemoryStatus.PROPOSED),
        last_seen_at=now_ms,
    )

    return Command(
        goto="next_kp",
        update={
            "kp_outcome": None,
            "explain_segments": None,
            "explain_plan_key": None,
            "explain_index": 0,
            "explain_done": False,
            "current_item_version_id": None,
            "submission": None,
            "example_result": None,
            "review_result": None,
            "last_verdict": None,
            "last_feedback": None,
            "last_node": None,
            "pending_question": None,
            "last_submission": None,
            "hint_level": 0,
            "hint_text": None,
            "answer_attempt": 1,
        },
    )


def next_kp(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
) -> Command:
    """找下一个 pending KP；有则设为 current → prepare，没有则 → summary。"""
    _ = ctx

    student_id = _state_int(state, "student_id")
    chapter_id = _state_int(state, "chapter_id")
    rows = repos.progress.list_for_chapter(student_id, chapter_id)

    next_row = next(
        (row for row in rows if row.get("status") == KPStatus.PENDING),
        None,
    )
    if next_row is None:
        return Command(goto="summary", update={"kp_id": None})

    next_kp_id = int(next_row["kp_id"])
    repos.progress.mark(student_id, next_kp_id, KPStatus.CURRENT)

    return Command(
        goto="prepare",
        update={
            "kp_id": next_kp_id,
            "strategy": int(next_row.get("strategy") or 0),
            "cycle": int(next_row.get("cycle") or 0),
            "kp_outcome": None,
            "current_item_version_id": None,
            "submission": None,
            "example_result": None,
            "review_result": None,
            "explain_segments": None,
            "explain_plan_key": None,
            "explain_index": 0,
            "explain_done": False,
            "last_verdict": None,
            "last_feedback": None,
            "last_node": None,
            "pending_question": None,
            "last_submission": None,
            "hint_level": 0,
            "hint_text": None,
            "answer_attempt": 1,
        },
    )


def summary(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    teacher: Teacher | None = None,
    now_ms: int,
) -> dict[str, Any]:
    """写 lesson_summary memory；写 event；结束 lesson_session；本节结束。"""
    _ = teacher  # M1a 用确定性总结；M2 可接 LLM 总结

    tenant_id = _state_int(state, "tenant_id")
    student_id = _state_int(state, "student_id")
    chapter_id = _state_int(state, "chapter_id")
    lesson_session_id = _state_int(state, "lesson_session_id")

    rows = repos.progress.list_for_chapter(student_id, chapter_id)
    # 每个课次使用独立的 graph thread。已讲未答也计入覆盖，单纯 CURRENT 不算。
    touched: set[int] = set()
    graded: dict[int, int] = {}
    for message in state.get("messages", []):
        meta = getattr(message, "response_metadata", {}).get("meta", {})
        if meta.get("kind") == "explain" and meta.get("kp_id"):
            touched.add(int(meta["kp_id"]))
    for event in repos.events.list_for_lesson(student_id, lesson_session_id):
        if event["name"] not in (EventName.ANSWER_SUBMITTED, EventName.HINT_USED):
            continue
        try:
            props = json.loads(event["props"])
            if not isinstance(props, dict):
                continue
            kp_id = int(props["kp_id"])
        except (KeyError, ValueError, TypeError):
            continue
        touched.add(kp_id)
        # The event is immutable. A recovered submission has a newer verdict in answer.
        verdict = event.get("answer_verdict")
        if verdict is None:
            verdict = props.get("verdict")
        if event["name"] == EventName.ANSWER_SUBMITTED and verdict in (
            Verdict.CORRECT, Verdict.INCORRECT, Verdict.PARTIAL
        ):
            graded[kp_id] = verdict

    assessable = [row for row in rows if row.get("assessment_mode") != AssessmentMode.EXPLANATION_ONLY]
    assessed_ids = {int(row["kp_id"]) for row in assessable}
    passed = {int(row["kp_id"]) for row in assessable if row.get("status") == KPStatus.PASSED}
    covered = [int(row["kp_id"]) for row in rows if int(row["kp_id"]) in touched]
    # A wrong diagnostic answer can reveal a gap even on a previously passed KP.
    mastered = [kp for kp in covered if kp in passed and graded.get(kp) == Verdict.CORRECT]
    explained = [kp for kp in covered if kp not in assessed_ids]
    weak = [kp for kp in covered if kp in assessed_ids and kp in graded and kp not in mastered]
    unverified = [kp for kp in covered if kp in assessed_ids and kp not in graded]
    chapter = repos.progress.chapter_progress(student_id, chapter_id)
    chapter_complete = bool(chapter and chapter.get("status") == ChapterStatus.MASTERED)
    structured = json.dumps(
        {
            "weak_kp_ids": weak,
            "covered_kp_ids": covered,
            "mastered_kp_ids": mastered,
            "explained_kp_ids": explained,
            "unverified_kp_ids": unverified,
            "chapter_progress": {"mastered": len(passed), "total": len(assessable)},
            "chapter_complete": chapter_complete,
            "next_review_kp_ids": weak,
        },
        ensure_ascii=False,
    )
    content = (
        f"本节覆盖 {len(covered)} 个知识点，已掌握 {len(mastered)} 个，"
        f"需复习 {len(weak)} 个，待验证 {len(unverified)} 个。"
    )
    if explained:
        content += f"另有 {len(explained)} 个知识点仅完成讲解，尚未验证。"
    content += f"本章累计掌握 {len(passed)}/{len(assessable)} 个可考核知识点。"

    # 幂等写入：memory_key / client_event_id 都按 lesson_session 固定。
    # 记忆写失败不能让本节无法收尾（见 graph-handoff 契约）；session/event 必须继续。
    try:
        repos.memory.upsert(
            tenant_id=tenant_id,
            student_id=student_id,
            chapter_id=chapter_id,
            kp_id=None,
            kind=int(MemoryKind.LESSON_SUMMARY),
            memory_key=f"lesson_summary:{lesson_session_id}",
            content=content,
            structured=structured,
            confidence=1.0,
            evidence_count=1,
            source=int(MemorySource.OBSERVED),
            status=int(MemoryStatus.CONFIRMED),
            last_seen_at=now_ms,
        )
    except Exception:
        pass

    ends_at_ms = int(state.get("ends_at_ms") or 0)
    timed_out = bool(ends_at_ms and now_ms >= ends_at_ms)
    reason = LessonEndReason.TIMEOUT if timed_out else LessonEndReason.COMPLETED
    event_name = (
        EventName.LESSON_TIMEOUT if timed_out else EventName.LESSON_COMPLETED
    )

    repos.sessions.update(
        lesson_session_id,
        status=int(LessonStatus.ENDED),
        ended_reason=int(reason),
        updated_at=now_ms,
    )
    repos.events.log(
        tenant_id=tenant_id,
        name=int(event_name),
        student_id=student_id,
        lesson_session_id=lesson_session_id,
        client_event_id=f"lesson_summary:{lesson_session_id}",
        props=structured,
        source=2,
        trace_id=ctx.trace_id,
        created_at=now_ms,
    )

    message = AIMessage(
        content=content,
        response_metadata={
            "meta": {
                "kind": "summary",
                "node": "summary",
                "visibility": "student",
                "chapter_complete": chapter_complete,
            }
        },
    )
    return {
        "messages": [message],
        "chapter_complete": chapter_complete,
        "kp_id": None,
    }


def time_check(
    state: TeachingState,
    *,
    now_ms: int,
) -> bool:
    """返回 True 表示还有时间；False 表示到点。

    这是条件边/纯函数，不是节点。`ends_at_ms <= now_ms` 即到点；
    没设置 ends_at_ms 时视为不限制时间（测试/早期 stub 方便）。
    """
    ends_at_ms = state.get("ends_at_ms")
    if not ends_at_ms:
        return True
    return now_ms < int(ends_at_ms)
