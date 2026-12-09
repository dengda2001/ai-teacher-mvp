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


def begin(
    state: TeachingState,
    *,
    repos: Repos,
    ctx: RunContext,
    now_ms: int,
) -> dict[str, Any]:
    """读取/恢复 active 课次；注入时间预算；检查章节是否完成。不扣课时。"""
    # 查询课程
    _todo("begin")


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
