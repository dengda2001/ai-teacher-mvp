"""LessonPlan / LessonStep 数据契约与校验；不含节点逻辑。"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any


class StepType(IntEnum):
    """教学步骤类型。"""

    EXPLAIN = 0      # 讲解
    EXAMPLE = 1      # 例题
    CHECK = 2        # 检查题
    RE_EXPLAIN = 3   # 换讲法重讲
    SUMMARY = 4      # 本节总结


@dataclass(frozen=True)
class LessonStep:
    """一个教学步骤；图按 step_type 分发。"""

    step_type: StepType             # 步骤类型
    segment_id: str                 # 稳定键，如 "heat:s1"
    block_ids: list[int] = field(default_factory=list)  # 当前 KP 的 lesson_block id
    item_id: int | None = None      # CHECK/EXAMPLE 用；item_version_id
    strategy: int = 0               # 本步讲法
    execution_res: str | None = None  # 执行结果；由节点写回


@dataclass(frozen=True)
class LessonPlan:
    """一个 KP 的小计划；M1a 可确定性生成，M2 可 LLM 生成。"""

    kp_id: int                      # 当前知识点
    strategy: int                   # 默认讲法
    steps: list[LessonStep]         # 有序步骤

    def to_dict(self) -> dict[str, Any]:
        """序列化，便于存 checkpoint/eval。"""
        return {
            "kp_id": self.kp_id,
            "strategy": self.strategy,
            "steps": [
                {
                    "step_type": int(s.step_type),
                    "segment_id": s.segment_id,
                    "block_ids": list(s.block_ids),
                    "item_id": s.item_id,
                    "strategy": s.strategy,
                    "execution_res": s.execution_res,
                }
                for s in self.steps
            ],
        }


def validate_plan(
    plan: LessonPlan,
    *,
    allowed_block_ids: set[int],
    allowed_item_ids: set[int],
    max_steps: int = 4,
    require_check: bool = False,
) -> list[str]:
    """校验计划是否合法；返回错误列表（空=合法）。

    约束：
    - 只能引用当前 KP 的 block/item
    - 最多 max_steps 步
    - strategy 在 0–7
    - require_check=True 时至少一个 CHECK
    """
    errors: list[str] = []
    if plan.kp_id <= 0:
        errors.append("kp_id must be positive")
    if not 0 <= plan.strategy <= 7:
        errors.append("plan.strategy must be 0..7")
    if not plan.steps:
        errors.append("plan.steps must not be empty")
    if len(plan.steps) > max_steps:
        errors.append(f"plan has {len(plan.steps)} steps > max_steps={max_steps}")

    seen_segments: set[str] = set()
    has_check = False
    for i, step in enumerate(plan.steps):
        if not isinstance(step.step_type, StepType):
            errors.append(f"step[{i}].step_type invalid")
        if not step.segment_id:
            errors.append(f"step[{i}].segment_id required")
        if step.segment_id in seen_segments:
            errors.append(f"step[{i}].segment_id duplicated: {step.segment_id}")
        seen_segments.add(step.segment_id)
        if not 0 <= step.strategy <= 7:
            errors.append(f"step[{i}].strategy must be 0..7")
        for block_id in step.block_ids:
            if block_id not in allowed_block_ids:
                errors.append(f"step[{i}].block_id not in current KP: {block_id}")
        if step.item_id is not None and step.item_id not in allowed_item_ids:
            errors.append(f"step[{i}].item_id not allowed: {step.item_id}")
        if step.step_type is StepType.CHECK:
            has_check = True
    if require_check and not has_check:
        errors.append("plan requires at least one CHECK step")
    return errors
