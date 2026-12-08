"""LangGraph 教学图执行态（TeachingState）。

只放“这次执行到哪”的执行态；领域状态在 DB：
- `kp_progress`：教学游标 + 掌握投影
- `answer`：作答证据
- `student_memory`：长期记忆
- `lesson_session` / `credit_txn`：课次与课时
"""
from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import MessagesState


class TeachingState(MessagesState, total=False):
    """教学图状态；所有字段可选，节点按需读写。"""

    # ---------------- 身份 / 会话 ----------------
    tenant_id: int                 # 租户 id；M1 固定 demo
    student_id: int                # 学生 user id
    chapter_id: int                # 当前章节 id
    kp_id: int | None              # 当前知识点 id；None 表示未进入 KP
    lesson_session_id: int         # 当前 40 分钟课次 id；thread_id=student:chapter

    # ---------------- 执行态 ----------------
    phase: int                     # 0=start,1=review,2=explain,3=practice,4=grade,5=summary
    step_index: int                # 当前 segment/题目在计划里的位置
    strategy: int                  # 当前讲法：0=default,1=worked_example,2=analogy,3=visual,4=step_by_step,5=prerequisite,6=contrastive,7=socratic
    cycle: int                     # 当前 KP 的重讲周期；0=首轮
    attempts: int                  # 本周期尝试次数
    replans: int                   # 本 KP 重讲次数
    current_item_id: int | None    # 当前题目 item id
    current_item_version_id: int | None  # 当前题目版本 id（answer 指向它）

    # ---------------- 上下文 / 记忆 ----------------
    context_pack: dict[str, Any]   # 当前 KP 的讲义/公式/图示/题目（不整章）
    memory_pack: dict[str, Any]    # 当前 KP + 最近 lesson_summary + confirmed 偏好
    student_state: dict[str, Any]  # kp_progress 投影快照
    messages: list[dict[str, Any]] # 最近 N 轮 + 摘要；不长期保留完整 transcript

    # ---------------- 学生回合 ----------------
    turn_kind: int                 # 0=before_answer,1=after_feedback
    followup_count: int            # 追问次数（指标用；先不设硬上限）
    return_to: str | None          # 追问后回到哪个节点；不指向判分节点
    last_verdict: dict[str, Any] | None  # 最近一次 grade 结果
    last_feedback: str | None      # 最近一次 feedback 文本（不改 verdict）
    review_items: list[int]        # 上节回顾的 item_version_id 列表（最多 2）
    review_submission: dict[str, Any] | None  # review 收到的 2 题答案
    review_results: list[dict[str, Any]] | None  # review_grade 的 2 题判分结果
    example_submission: dict[str, Any] | None  # worked_example 的提交；skip 时为空
    example_result: dict[str, Any] | None  # example_grade 的自检结果；不写 DB
    example_skipped: bool          # 例题是否跳过
    hint_level: int                # 当前提示等级；0=未使用

    # ---------------- 时间 ----------------
    time_budget_s: int             # 本节预算，通常 2400
    ends_at_ms: int                # 本节结束时间（UTC epoch ms）
    remaining_s: int               # 剩余秒数；由 ends_at_ms 计算

    # ---------------- 提交 / 对账 ----------------
    pending_commit_id: str | None  # 仅 debug/replay 提示；不作为强制事务协议
    state_version: int             # 投影版本；resume 对账用
    chapter_complete: bool         # 从 v_chapter_progress 读，不从图 END 推断
    lesson_end_reason: str | None  # completed/timeout/user_exit/error/chapter_done
