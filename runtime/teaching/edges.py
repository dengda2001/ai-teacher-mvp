"""条件边（conditional edge）的路由函数。

这里只做“读 state → 返回下一节点名”，不调用 LLM、不写 DB。
节点负责准备 state；边负责决定下一跳，两者分开更好测试。

目前实现 begin / prepare / review_prev 之后的路由；
review_grade、decide 等节点完成后再在这里补对应函数。
"""
from __future__ import annotations

from .nodes import time_check
from .state import TeachingState


def route_after_begin(state: TeachingState, *, now_ms: int) -> str:
    """begin 之后：章节完成 / 超时 → summary；否则 → prepare。"""
    if state.get("chapter_complete", False):
        return "summary"
    if not time_check(state, now_ms=now_ms):
        return "summary"
    return "prepare"


def route_after_prepare(state: TeachingState, *, now_ms: int) -> str:
    """prepare 之后：没有 KP / 超时 → summary；否则按 review_done 分流。"""
    if state.get("kp_id") is None:
        return "summary"
    if not time_check(state, now_ms=now_ms):
        return "summary"
    if state.get("review_done", False):
        return "explain_kp"
    return "review_prev"


def route_after_review_prev(state: TeachingState, *, now_ms: int) -> str:
    """review_prev 之后：超时 → summary；有复习题 → review；否则 → explain。"""
    if not time_check(state, now_ms=now_ms):
        return "summary"
    if state.get("review_done", True):
        return "explain_kp"
    return "review"
