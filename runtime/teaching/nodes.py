"""教学图节点签名。

边界：
- 这里只定义签名 + 中文 docstring；**内部逻辑由 dd 在 T2 实现**。
- 每个 `raise NotImplementedError` 都指向 `docs/graph-handoff.md` 的对应节点。
- 节点通过 `Repos` 读写 DB；不直接 import SQLite/FastAPI/LangGraph。
"""
from __future__ import annotations

from typing import Any

from domain.repositories import Repos

from .contracts import Decision, Grader, RunContext, Teacher
from .state import TeachingState


def _todo(node: str) -> None:
    raise NotImplementedError(
        f"T2: {node} 未实现；按 docs/graph-handoff.md 的「{node}」提示实现。"
    )


# 小于这个值的时间戳，按“秒”解释；否则按“毫秒”解释。
# 这样兼容旧 seed 里的 0/2400，也兼容 API 写入的 epoch ms。
_EPOCH_MS_THRESHOLD = 1_000_000_000_000


def _state_int(state: TeachingState, key: str) -> int:
    """从 state 读取必填整数；缺失或类型不对时给出明确错误。"""
    value = state.get(key)
    if not isinstance(value, int):
        raise ValueError(f"begin 需要 state['{key}'] 为 int，实际是 {type(value).__name__}")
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
    - 只清理 stale active；如果没有 active，返回错误让 API 建新 session。
    - 新 thread 时补上本节默认字段；resume 时保留已有字段，不覆盖进度。
    """
    # 1. 先取学生和章节；这两个值由 API 在启动 graph 时放进 state。
    student_id = _state_int(state, "student_id")
    chapter_id = _state_int(state, "chapter_id")

    # 2. 清理过期 active（begin 只做恢复，不负责新建课次）。
    #    这一步是幂等的：只会把 stale 的 active 标记为 expired。
    repos.sessions.expire_stale(now_ms)

    # 3. 查当前 active 课次。一个学生同章最多一个 active（schema 有 partial unique index）。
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

    # 4. 章节是否已经掌握：status=2 表示 mastered（见 v_chapter_progress）。
    #    这个标记只用于 begin 之后选择 summary 还是 prepare。
    progress = repos.progress.chapter_progress(student_id, chapter_id)
    chapter_complete = bool(progress and progress.get("status") == 2)

    # 5. 新 thread 的默认值：只在字段不存在时写入，避免 resume 时覆盖已有进度。
    defaults: dict[str, Any] = {
        "current_item_version_id": None,
        "review_done": False,
        "review_items": [],
        "review_index": 0,
        "review_deadline_ms": 0,
        "last_node": None,
        "pending_question": None,
        "last_verdict": None,
        "last_feedback": None,
        "hint_level": 0,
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
    """选当前 KP；装配 context_pack + memory_pack；首次进入章节时补齐 kp_progress。"""
    _todo("prepare")


def review_prev(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
) -> dict[str, Any]:
    """有上节 lesson_summary 时抽 2 道复习题；没有则跳过。不计 mastery。"""
    _todo("review_prev")


def review(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    event: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """interrupt 出第 review_index 道复习题；只收答案，不判分、不写库。"""
    _todo("review")


def review_grade(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    grader: Grader,
) -> dict[str, Any]:
    """判当前复习题：grade_item(source=2)，写 answer(source=2)，反馈；不计 mastery。"""
    _todo("review_grade")


def explain_kp(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    teacher: Teacher,
) -> dict[str, Any]:
    """按当前 KP 慢讲；用 memory_pack/strategy；输出 Explanation；不写 DB。"""
    _todo("explain_kp")


def worked_example(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    event: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """interrupt 出 1 道例题；提交/跳过后才给解答；只收输入，不判分。"""
    _todo("worked_example")


def example_grade(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    grader: Grader,
) -> dict[str, Any]:
    """对例题提交调用 grade_item(source=example)；只算结果，不写 answer/mastery。"""
    _todo("example_grade")


def example_solution(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
) -> dict[str, Any]:
    """展示例题解答/对照讲解；提交或跳过后才进入；不计 mastery。"""
    _todo("example_solution")


def practice(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    event: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """interrupt 出练习题；resume 收 answer 或 question；作答前不写 DB。"""
    _todo("practice")


def grade(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    grader: Grader,
    event: dict[str, Any],
) -> dict[str, Any]:
    """practice 专用判分；写 answer，更新 kp_progress；生成 feedback 内容。"""
    _todo("grade")


def student_turn(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    event: dict[str, Any],
) -> dict[str, Any]:
    """共享追问闸门：按 last_node 查表决定 question/continue/retry 的落点。"""
    _todo("student_turn")


def followup_agent(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    teacher: Teacher,
    event: dict[str, Any],
) -> dict[str, Any]:
    """回答学生追问；按 last_node 判断可见性；不改 verdict/mastery；回到 student_turn。"""
    _todo("followup_agent")


def decide(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
) -> Decision:
    """纯代码路由：下一题 / 重讲 / 下一 KP / summary；不调用 LLM。"""
    _todo("decide")


def finish_kp(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
) -> dict[str, Any]:
    """标记 KP passed/abandoned；更新 strategy_effect/misconception evidence。"""
    _todo("finish_kp")


def next_kp(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
) -> dict[str, Any]:
    """找下一个 pending KP；没有则转 summary。"""
    _todo("next_kp")


def summary(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    teacher: Teacher | None = None,
) -> dict[str, Any]:
    """写 lesson_summary memory；写 event；结束 lesson_session；本节结束。"""
    _todo("summary")


def time_check(
    state: TeachingState,
    *,
    now_ms: int,
) -> bool:
    """返回 True 表示还有时间；False 表示到点。函数/条件边，不是节点。"""
    _todo("time_check")
