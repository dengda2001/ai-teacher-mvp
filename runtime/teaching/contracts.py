"""教学运行时契约：Teacher/Grader/Memory 等协议与结果类型。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol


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

    def explain_stream(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
        on_chunk: Callable[[str], None],
    ) -> Explanation:
        """流式讲解：每段调用 on_chunk，返回最终 Explanation。

        实现可以调用 LLM 的 stream API；on_chunk 只负责把文本片段交给节点，
        不要在这里写 DB 或改变 state。
        """

    def feedback(
        self,
        item: dict[str, Any],
        submitted: str,
        result: GradeResult,
        *,
        trace_id: str | None = None,
    ) -> str:
        """生成学生可读的反馈；不改 verdict。"""

    def answer(
        self,
        question: str,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
    ) -> str:
        """回答学生追问；作答前不能泄漏答案/完整解法，不改 verdict。"""

    def answer_stream(
        self,
        question: str,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        on_chunk: Callable[[str], None],
    ) -> str:
        """流式回答追问；每段调用 on_chunk，返回完整文本。"""

    def hint(
        self,
        item: dict[str, Any],
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        hint_level: int,
    ) -> str:
        """生成第 hint_level 级提示；不泄漏答案/完整解法/答案数值。"""


class Planner(Protocol):
    """讲解分段规划器；M1a 可以是 Stub/规则，M2 可以接 LLM。"""

    def plan_segments(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
    ) -> list[dict[str, Any]]:
        """把当前 KP 拆成 1–4 段；只返回 block_ids/标题/goal，不返回答案。"""


class Grader(Protocol):
    """判分器；按 item_type 路由规则/LLM judge。"""

    def __call__(
        self,
        item: dict[str, Any],
        submitted: str,
        *,
        trace_id: str | None = None,
    ) -> GradeResult:
        """返回 GradeResult；无法判定返回 verdict=2 (needs_judge)。"""
