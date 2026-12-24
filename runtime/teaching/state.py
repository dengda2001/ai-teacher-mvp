"""LangGraph 教学图执行态（TeachingState）。

只放“这次执行到哪”的执行态；领域状态在 DB：
- `kp_progress`：教学游标 + 掌握投影
- `answer`：作答证据
- `student_memory`：长期记忆
- `lesson_session` / `credit_txn`：课次与课时

thread 约定：`thread_id = student_id:chapter_id:lesson_session_id`。
每节课一个新 thread，`messages` 天然从空开始；同一节课 resume 才复用 checkpoint。
"""
from __future__ import annotations

from typing import Any

from langgraph.graph import MessagesState


class TeachingState(MessagesState, total=False):
    """教学图状态；所有字段可选，节点按需读写。messages 由 MessagesState 提供。"""

    # ---------------- 身份 / 会话锚点 ----------------
    tenant_id: int                 # 租户 id；M1 固定 demo
    student_id: int                # 学生 user id
    chapter_id: int                # 当前章节 id
    kp_id: int | None              # 当前知识点 id；None 表示未进入 KP
    lesson_session_id: int         # 当前 40 分钟课次 id；thread_id 的最后一段
    current_item_version_id: int | None  # 当前交互 item_version（review/example/practice）；interrupt 前写入

    # ---------------- 讲解 / 重讲控制 ----------------
    strategy: int                  # 当前讲法：M1a 只用 0=default,1=worked_example,4=step_by_step
    cycle: int                     # 当前 KP 的重讲周期；0=首轮，重讲 +1
    answer_attempt: int            # 当前题第几次作答；默认 1，retry 同一题才 +1

    # ---------------- 讲解分段计划 ----------------
    explain_segments: list[dict[str, Any]] | None  # explain_plan 生成的段落；None=未规划
    explain_plan_key: str | None   # plan 作用域：kp_id:strategy:cycle；相同则复用
    explain_index: int             # 当前讲到第几段；0=第一段
    explain_done: bool             # 当前 KP 的讲解段是否已全部讲完
    plan_version_id: int | None    # 课次固定的共享计划版本；None=旧数据/兼容读法
    plan_capability: str           # structured（结构化计划）| legacy_limited（能力受限旧读法）
    plan_segments: list[dict[str, Any]] | None  # 由固定计划投影的本 KP 分段；explain_plan 直接使用

    # ---------------- 复习（一题一题出） ----------------
    review_done: bool              # 本节复习是否完成；两题问完/超时后 True
    review_timeout: bool           # 复习是否因超时跳过剩余题（explain 先做回顾）
    review_items: list[int]        # 预选的 2 个 review item_version_id
    review_index: int              # 当前复习第几题：0 或 1（判分后指向下一题）
    review_deadline_ms: int        # 复习 5 分钟截止时间（epoch ms）
    review_result: dict[str, Any] | None  # 最近一次复习判分结果；review_feedback 闸门/适配层用

    # ---------------- student_turn / 反馈 ----------------
    last_node: str | None          # 哪个阶段进入 student_turn；查表决定 question/continue 落点
    pending_question: str | None   # 当前学生问题原文；student_turn → followup_agent 用
    last_verdict: dict[str, Any] | None  # {verdict, level, evidence_n}；decide 用
    last_feedback: str | None      # 最近一次给学生看的反馈文本
    last_submission: dict[str, Any] | None  # 最近一次提交；仅 after_feedback（grade/review_feedback）追问可用
    asked_item_id: int | None  # Pre-submission question for this practice item.
    hint_level: int                # 当前题提示等级；0=未使用
    hint_text: str | None          # 当前题最近一级提示文本；hint_level=0 时为空；跨 interrupt 复用

    # ---------------- 一次性 payload ----------------
    submission: dict[str, Any] | None  # 当前 review/example/practice 提交；判分后清空
    example_result: dict[str, Any] | None  # 例题自检结果；example_solution 用

    # ---------------- 时间 ----------------
    ends_at_ms: int                # 本节结束时间（UTC epoch ms）

    # ---------------- 路由阈值（当前 KP） ----------------
    assessment_mode: int           # 0=evidence, 1=explanation_only
    threshold: float               # 当前 KP 的掌握阈值
    min_evidence: int              # 当前 KP 的最少证据数
    chapter_complete: bool         # 从 v_chapter_progress 读；begin → summary 的路由标记
    kp_outcome: int | None         # decide → finish_kp：KPStatus.PASSED / ABANDONED

    # ---------------- 上下文 / 记忆 ----------------
    # 只在prepare/grade等节点从db刷新
    context_pack: dict[str, Any]   # 当前 KP 的讲义/公式/图示；换 KP 清空；不含 solution
    memory_pack: dict[str, Any]    # 当前 KP 记忆包；prepare 刷新，finish/summary 后清空
