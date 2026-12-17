"""领域枚举：数据库里用 int 存储，代码里用 IntEnum 比较。

只放跨 repository / graph 共享的枚举；临时状态不要放这里。
"""
from __future__ import annotations

from enum import IntEnum


class KPStatus(IntEnum):
    """kp_progress.status：知识点教学状态。"""

    PENDING = 0     # 还没开始
    CURRENT = 1     # 当前正在教
    PASSED = 2      # 已达标
    ABANDONED = 3   # 放弃/暂时跳过


class ChapterStatus(IntEnum):
    """v_chapter_progress.status：章节整体状态。"""

    NOT_STARTED = 0   # 还没开始
    IN_PROGRESS = 1   # 进行中
    MASTERED = 2      # 所有 required KP 已通过
    NEEDS_REVIEW = 3  # 有 KP 被 abandoned


class LessonStatus(IntEnum):
    """lesson_session.status：课次状态。"""

    SCHEDULED = 0   # 已排课
    ACTIVE = 1      # 进行中
    PAUSED = 2      # 暂停
    ENDED = 3       # 已结束
    EXPIRED = 4     # 过期


class ItemPurpose(IntEnum):
    """item.purpose：题目用途。"""

    EXAMPLE = 0    # 例题
    PRACTICE = 1   # 练习题


class AssessmentMode(IntEnum):
    """knowledge_point.assessment_mode：这个 KP 怎么判定掌握。"""

    EVIDENCE = 0          # 看 evidence/level 是否达标
    EXPLANATION_ONLY = 1  # 没有自动判分题，讲完即过


class MemoryKind(IntEnum):
    """student_memory.kind：长期记忆类型。"""

    MISCONCEPTION = 0    # 典型错误/误解
    PREFERENCE = 1       # 学习偏好
    STRATEGY_EFFECT = 2  # 哪种讲法有效
    LESSON_SUMMARY = 3   # 每节总结（review_prev 读）
    GOAL = 4             # 学习目标


class AnswerSource(IntEnum):
    """answer.source：这条作答来自哪个教学环节。"""

    PRACTICE = 0     # 练习题
    EXAMPLE = 1      # 例题
    DIAGNOSTIC = 2   # 复习/诊断题


class Verdict(IntEnum):
    """answer.verdict：判分结论。"""

    INCORRECT = 0
    CORRECT = 1
    NEEDS_JUDGE = 2
    PARTIAL = 3
    ERROR = 4
    NOT_GRADED = 5


class MemorySource(IntEnum):
    """student_memory.source：记忆来源。"""

    OBSERVED = 0      # 系统/规则直接观察到
    LLM_INFERRED = 1  # LLM 推断
    ADMIN = 2         # 管理员确认/修改


class MemoryStatus(IntEnum):
    """student_memory.status：记忆状态。"""

    PROPOSED = 0
    CONFIRMED = 1
    REJECTED = 2
    EXPIRED = 3


class LessonEndReason(IntEnum):
    """lesson_session.ended_reason：课次结束原因。"""

    COMPLETED = 0
    TIMEOUT = 1
    USER_EXIT = 2
    ERROR = 3


class EventName(IntEnum):
    """event.name：产品事件编号（见 docs/contracts.md）。"""

    TRIAL_STARTED = 0
    TRIAL_COMPLETED = 1
    CREDIT_ADDED = 2
    CREDIT_USED = 3
    LESSON_STARTED = 4
    LESSON_COMPLETED = 5
    LESSON_TIMEOUT = 6
    ANSWER_SUBMITTED = 7
    HINT_USED = 8
    SESSION_RESUMED = 9
    REVISIT = 10
    CHAPTER_MASTERED = 11
    REFUND = 12


class TurnStatus(IntEnum):
    """turn_idempotency.status：适配层 turn 幂等记录状态。"""

    RUNNING = 0
    COMPLETED = 1
    FAILED = 2


class TurnLogKind(IntEnum):
    """turn_log.kind：timeline 条目 / prompt 快照类型。"""

    EXPLAIN = 0
    FOLLOWUP = 1
    EXAMPLE = 2
    PRACTICE = 3
    REVIEW = 4
    SUMMARY = 5
    PROMPT_SNAPSHOT = 6


