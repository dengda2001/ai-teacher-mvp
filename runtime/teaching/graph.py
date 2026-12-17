"""完整教学图：节点注册、条件边、并行 fan-out / join。

图的结构：
    START → begin → prepare
    prepare ─┬→ review_prev → review → review_grade → student_turn(review_feedback)
             │                    continue → review / review_end
             └→ explain_plan
    review_end + explain_plan → explain_kp（join）
    explain_kp → student_turn → worked_example → example_grade → example_solution
    → practice → grade → student_turn → decide → finish_kp/next_kp/summary → END

节点内部用 Command 做路由；只有 begin/prepare/review_prev 返回 dict，需要
edges.py 的条件边函数。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from domain.repositories import Repos

from . import nodes
from .contracts import Grader, Planner, RunContext, Teacher
from .edges import (
    route_after_begin,
    route_after_prepare,
    route_after_review_prev,
)
from .nodes import time_check
from .state import TeachingState


def _default_now_ms() -> int:
    """默认时钟：UTC epoch ms；测试可以注入固定时钟。"""
    return int(time.time() * 1000)


@dataclass(frozen=True)
class GraphDeps:
    """构建图所需的依赖；由 API/测试注入。"""

    repos: Repos
    ctx: RunContext
    teacher: Teacher
    grader: Grader
    planner: Planner
    now_fn: Callable[[], int] = field(default=_default_now_ms)
    # 可选 checkpointer；API/冒烟测试注入 InMemorySaver/SqliteSaver 以支持 interrupt resume。
    checkpointer: Any | None = None


def build_graph(deps: GraphDeps) -> Any:
    """构建并编译完整教学图。"""
    now = deps.now_fn

    def time_up_summary(state: TeachingState) -> Command | None:
        """交互节点/resume 入口的时间盒守卫：到点直接进入 summary。"""
        if time_check(state, now_ms=now()):
            return None
        return Command(
            goto="summary",
            update={
                "pending_question": None,
                "submission": None,
                "last_feedback": "本节时间已到，进入总结。",
            },
        )

    # --- 节点包装：把 repos/ctx/teacher/grader/planner/now_fn 注入节点 ---
    def begin(state: TeachingState) -> dict[str, Any]:
        return nodes.begin(
            state, repos=deps.repos, ctx=deps.ctx, now_ms=now()
        )

    def prepare(state: TeachingState) -> dict[str, Any]:
        return nodes.prepare(state, repos=deps.repos, ctx=deps.ctx)

    def review_prev(state: TeachingState) -> dict[str, Any]:
        return nodes.review_prev(
            state, repos=deps.repos, ctx=deps.ctx, now_ms=now()
        )

    def review(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        return nodes.review(
            state, repos=deps.repos, ctx=deps.ctx, now_ms=now()
        )

    def review_grade(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        return nodes.review_grade(
            state,
            repos=deps.repos,
            ctx=deps.ctx,
            grader=deps.grader,
            now_ms=now(),
        )

    def review_end(state: TeachingState) -> dict[str, Any]:
        """review 分支的收口节点；与 explain_plan 做 join。"""
        return {"review_done": True}

    def explain_plan(state: TeachingState) -> dict[str, Any]:
        return nodes.explain_plan(
            state, repos=deps.repos, ctx=deps.ctx, planner=deps.planner
        )

    def explain_kp(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        result = nodes.explain_kp(
            state, repos=deps.repos, ctx=deps.ctx, teacher=deps.teacher
        )
        # explain_kp 正常返回 dict；explain_done 时返回 Command(goto=worked_example)。
        # 统一包成 Command，避免同时存在静态边 + Command 造成双路由。
        if isinstance(result, Command):
            return result
        return Command(goto="student_turn", update=result)

    def worked_example(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        return nodes.worked_example(state, repos=deps.repos, ctx=deps.ctx)

    def example_grade(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        return nodes.example_grade(
            state, repos=deps.repos, ctx=deps.ctx, grader=deps.grader
        )

    def example_solution(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        return nodes.example_solution(state, repos=deps.repos, ctx=deps.ctx)

    def practice(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        return nodes.practice(
            state, repos=deps.repos, ctx=deps.ctx, teacher=deps.teacher
        )

    def grade(state: TeachingState) -> dict[str, Any]:
        return nodes.grade(
            state,
            repos=deps.repos,
            ctx=deps.ctx,
            grader=deps.grader,
            event={},
            now_ms=now(),
            teacher=deps.teacher,
        )

    def student_turn(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        return nodes.student_turn(state, repos=deps.repos, ctx=deps.ctx)

    def followup_agent(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        return nodes.followup_agent(
            state, repos=deps.repos, ctx=deps.ctx, teacher=deps.teacher
        )

    def decide(state: TeachingState) -> Any:
        return nodes.decide(
            state, repos=deps.repos, ctx=deps.ctx, now_ms=now()
        )

    def finish_kp(state: TeachingState) -> Any:
        return nodes.finish_kp(
            state, repos=deps.repos, ctx=deps.ctx, now_ms=now()
        )

    def next_kp(state: TeachingState) -> Any:
        stopped = time_up_summary(state)
        if stopped is not None:
            return stopped
        return nodes.next_kp(state, repos=deps.repos, ctx=deps.ctx)

    def summary(state: TeachingState) -> dict[str, Any]:
        return nodes.summary(
            state,
            repos=deps.repos,
            ctx=deps.ctx,
            teacher=deps.teacher,
            now_ms=now(),
        )

    builder = StateGraph(TeachingState)

    # 注册所有节点
    for name, fn in (
        ("begin", begin),
        ("prepare", prepare),
        ("review_prev", review_prev),
        ("review", review),
        ("review_grade", review_grade),
        ("review_end", review_end),
        ("explain_plan", explain_plan),
        ("explain_kp", explain_kp),
        ("worked_example", worked_example),
        ("example_grade", example_grade),
        ("example_solution", example_solution),
        ("practice", practice),
        ("grade", grade),
        ("student_turn", student_turn),
        ("followup_agent", followup_agent),
        ("decide", decide),
        ("finish_kp", finish_kp),
        ("next_kp", next_kp),
        ("summary", summary),
    ):
        builder.add_node(name, fn)

    # begin：chapter_complete/timeout → summary，否则 prepare
    builder.add_edge(START, "begin")
    builder.add_conditional_edges(
        "begin",
        lambda state: route_after_begin(state, now_ms=now()),
        {"summary": "summary", "prepare": "prepare"},
    )

    # prepare：fan-out 到 review_prev 和 explain_plan（并行）
    builder.add_conditional_edges(
        "prepare",
        lambda state: route_after_prepare(state, now_ms=now()),
        {
            "summary": "summary",
            "review_prev": "review_prev",
            "explain_plan": "explain_plan",
        },
    )

    # review_prev：有题→review；跳过→review_end
    builder.add_conditional_edges(
        "review_prev",
        lambda state: route_after_review_prev(state, now_ms=now()),
        {
            "summary": "summary",
            "review": "review",
            "review_end": "review_end",
        },
    )

    # 两条并行分支都完成后才进入 explain_kp
    builder.add_edge(["review_end", "explain_plan"], "explain_kp")

    # 返回 dict 的非交互节点用静态边；Command 节点不需要再配边
    builder.add_edge("grade", "student_turn")
    builder.add_edge("summary", END)

    return builder.compile(checkpointer=deps.checkpointer)
