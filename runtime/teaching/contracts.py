"""教学运行时契约：Teacher/Grader/Memory 等协议与结果类型。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class RunContext:
    """一次运行/调用的上下文，用于串 trace。"""

    trace_id: str                  # 一次 run 的 trace id
    thread_id: str                 # student_id:chapter_id:lesson_session_id
    lesson_session_id: int         # 当前课次
    kp_id: int | None              # 当前知识点
    step: str                      # explain/example/practice/grade/feedback/judge/tool
    purpose: str                   # 更细的用途；写 trace/cost 用


@dataclass(frozen=True)
class GradeResult:
    """判分结果。

    verdict: 0=incorrect,1=correct,2=needs_judge,3=partial,4=error,5=not_graded
    score: 0–1；partial/needs_judge 可为 None
    detail: 给前端/日志的简短理由
    """

    verdict: int
    score: float | None = None
    detail: str = ""


@dataclass(frozen=True)
class Explanation:
    """讲解输出契约；节点只把这份结果写回 state。"""

    text: str
    strategy: int = 0
    source_refs: list[dict[str, Any]] = field(default_factory=list)
    visual_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Decision:
    """`decide` 的路由结果；纯代码产生。"""

    next: str                      # "explain"|"practice"|"re_explain"|"next_kp"|"summary"
    updates: dict[str, Any] = field(default_factory=dict)


class Teacher(Protocol):
    """讲解/反馈生成器；实现可以是 Stub、LLM、create_agent。"""

    def explain(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
    ) -> Explanation:
        """按当前 KP/学生状态/策略生成讲解。"""

    def feedback(
        self,
        item: dict[str, Any],
        submitted: str,
        result: GradeResult,
    ) -> str:
        """生成学生可读的反馈；不改 verdict。"""


class Grader(Protocol):
    """判分器；按 item_type 路由规则/LLM judge。"""

    def __call__(self, item: dict[str, Any], submitted: str) -> GradeResult:
        """返回 GradeResult；无法判定返回 verdict=2 (needs_judge)。"""
