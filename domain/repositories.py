"""Repository 接口（协议）。

边界：
- 这里只定义接口，不写 SQL；adapter 在 `infra/`（T3/T5 由 Claude 实现）。
- domain / graph 只依赖这些 Protocol，不依赖 SQLite/Postgres。
- 返回值统一用 `Row = dict[str, Any]`，字段名与 `db/schema.sql` 一致。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from .enums import ItemPurpose, KPStatus

Row = dict[str, Any]


class SessionRepo(Protocol):
    """lesson_session（课次）读写。"""

    def get_active(self, student_id: int, chapter_id: int) -> Row | None:
        """取该学生该章当前 active（进行中）的课次；没有返回 None。"""

    def get(self, lesson_session_id: int) -> Row | None:
        """按 id 取课次。"""

    def create(
        self,
        *,
        tenant_id: int,
        student_id: int,
        product_id: int,
        chapter_id: int,
        time_budget_s: int,
        credits_charged: int,
        started_at: int,
        ends_at: int,
    ) -> int:
        """创建课次，返回 lesson_session_id。扣费不在这里。"""

    def update(self, lesson_session_id: int, **fields: Any) -> None:
        """更新课次字段（status/remaining_s/ended_reason 等）。"""

    def expire_stale(self, now_ms: int, grace_s: int = 60) -> int:
        """把从未开始（started_at IS NULL）且 created_at + time_budget_s + grace < now
        的 scheduled 课次标 expired；返回数量。

        active 课次即使超时也不静默过期：仍可加载并由 summary 以 TIMEOUT 结算。
        """


class ProgressRepo(Protocol):
    """kp_progress（教学游标 + 掌握投影）。"""

    def get(self, student_id: int, kp_id: int) -> Row | None:
        """取学生某个 KP 的进度。"""

    def list_for_chapter(self, student_id: int, chapter_id: int) -> list[Row]:
        """取该学生该章所有 KP 进度，按 kp ordinal 排序。"""

    def chapter_progress(self, student_id: int, chapter_id: int) -> Row | None:
        """读 v_chapter_progress：status/coverage/avg_level；没有进度返回 None。"""

    def seed_for_chapter(self, student_id: int, chapter_id: int) -> None:
        """为章节所有 KP 建 pending 行（幂等）。"""

    def upsert(self, student_id: int, kp_id: int, **fields: Any) -> None:
        """插入/更新进度字段。"""

    def mark(self, student_id: int, kp_id: int, status: KPStatus) -> None:
        """设置 KP 状态：KPStatus.PENDING/CURRENT/PASSED/ABANDONED。

        设置 CURRENT 时，同一学生同一章旧的 CURRENT 会被降回 PENDING（满足唯一 current）。
        """


class ItemRepo(Protocol):
    """item / item_version（题库）。"""

    def approved_for_kp(self, kp_id: int, purpose: ItemPurpose | None = None) -> list[Row]:
        """取当前 approved（已审核）版本；purpose=EXAMPLE/PRACTICE。"""

    def approved_for_chapter(
        self, chapter_id: int, purpose: ItemPurpose | None = None
    ) -> list[Row]:
        """取整章 approved 题（用于上节回顾/章节 checkpoint）。"""

    def by_version_id(self, item_version_id: int) -> Row | None:
        """按 item_version_id 取题目内容。"""

    def example_for_kp(self, kp_id: int) -> Row | None:
        """取该 KP 的例题（purpose=0）。"""


class ContentRepo(Protocol):
    """课程内容：知识点、讲义块、公式、图示、科目。"""

    def subject(self, chapter_id: int) -> Row | None:
        """取章节所属科目（code/name），用于选择 teacher prompt。"""

    def kp(self, kp_id: int) -> Row | None:
        """取知识点（title/anchor/threshold/min_evidence/assessment_mode 等）。"""

    def blocks(self, kp_id: int) -> list[Row]:
        """取讲义块，按 ordinal。"""

    def equations(self, kp_id: int) -> list[Row]:
        """取公式，按 ordinal。"""

    def visuals(self, kp_id: int) -> list[Row]:
        """取图示/动画，按 ordinal。"""


class AnswerRepo(Protocol):
    """answer（作答证据）。"""

    def insert(
        self,
        *,
        submission_id: str,
        tenant_id: int,
        student_id: int,
        lesson_session_id: int,
        item_version_id: int,
        cycle: int,
        attempt_no: int,
        strategy: int,
        submitted: str,
        verdict: int,
        score: float | None,
        source: int,
        time_s: float,
        trace_id: str | None,
        created_at: int,
    ) -> int:
        """插入一条作答；submission_id 幂等。"""

    def get_by_submission_id(self, submission_id: str) -> Row | None:
        """按确定性 submission_id 取作答行（用于幂等保存与找回待判记录）。"""

    def lesson_regrades(self, student_id: int, lesson_id: int) -> list[Row]:
        """Pending and recovered practice submissions belonging to this lesson."""

    def list_pending(
        self,
        student_id: int,
        *,
        kp_id: int | None = None,
        lesson_session_id: int | None = None,
        cycle: int | None = None,
        source: int | None = None,
    ) -> list[Row]:
        """列出待判作答（verdict=needs_judge/error），含原提交与定位元数据。"""

    def list_for_kp(self, student_id: int, kp_id: int, cycle: int | None = None) -> list[Row]:
        """取某 KP 的作答历史。"""

    def first_attempts(self, student_id: int, kp_id: int, cycle: int) -> list[Row]:
        """取某周期首次作答（attempt_no=1），用于掌握度重算。"""


class MemoryRepo(Protocol):
    """student_memory（长期记忆）。"""

    def load_pack(
        self, student_id: int, kp_id: int | None, limit: int = 10,
        *, chapter_id: int | None = None,
    ) -> list[Row]:
        """取 memory pack：当前 KP + 最近 lesson_summary + confirmed 偏好。"""

    def upsert(
        self,
        *,
        tenant_id: int,
        student_id: int,
        kind: int,
        memory_key: str,
        content: str,
        structured: str | None,
        confidence: float,
        evidence_count: int,
        source: int,
        status: int,
        chapter_id: int | None = None,
        kp_id: int | None = None,
        last_seen_at: int,
    ) -> None:
        """按 (student_id, kind, memory_key) 合并/插入记忆。"""

    def list(self, student_id: int, kind: int | None = None, status: int | None = None) -> list[Row]:
        """列出记忆（学生端查看/删除、管理员确认）。"""


class EventRepo(Protocol):
    """event（产品事件/审计）。"""

    def list_for_lesson(self, student_id: int, lesson_session_id: int) -> list[Row]:
        """按写入顺序读取该学生本课次的事件。"""

    def log(
        self,
        *,
        tenant_id: int,
        name: int,
        student_id: int | None = None,
        lesson_session_id: int | None = None,
        client_event_id: str | None = None,
        props: str | None = None,
        source: int = 0,
        trace_id: str | None = None,
        created_at: int,
    ) -> None:
        """写一条事件；client_event_id 幂等。"""


class StepRepo(Protocol):
    """step 级原子提交：answer + kp_progress 重算 + event。"""

    def commit_practice_answer(
        self,
        *,
        answer: dict[str, Any],
        kp_id: int,
        event: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """单事务写入 practice answer、重算并投影 kp_progress，可选写 event。

        返回 answer_id / new_answer / stored（命中既有 submission 或自然键时为首写行）
        / correct_n / wrong_n / evidence_n / level；首判为准，重复提交不覆盖。
        """


class PlanRepo(Protocol):
    """Shared structure snapshots and versioned learning plans."""

    def for_session(self, lesson_session_id: int) -> Row | None:
        ...

    def current_version(self, chapter_id: int) -> Row | None:
        ...

    def get_version(self, version_id: int) -> Row | None:
        ...

    def session_capability(self, lesson_session_id: int) -> Row | None:
        ...


class BffRepo(Protocol):
    """API/BFF 适配层持久化（幂等记录、turn 日志、开课事务）。"""

    def get_idempotency(self, lesson_session_id: int, action_id: str) -> Row | None:
        ...

    def get_running_turn(self, lesson_session_id: int) -> Row | None:
        ...

    def list_turn_log(self, lesson_session_id: int) -> list[Row]:
        ...

    def allocate_event_seq(self, lesson_session_id: int) -> int:
        ...

    def open_lesson_atomic(
        self, *, student_id: int, chapter_id: int, product_code: str, now_ms: int
    ) -> tuple[str, Row | None]:
        ...


@dataclass(frozen=True)
class Repos:
    """节点依赖的 repository 集合；由 adapter 注入，便于测试替身。"""

    sessions: SessionRepo
    progress: ProgressRepo
    items: ItemRepo
    content: ContentRepo
    answers: AnswerRepo
    memory: MemoryRepo
    events: EventRepo
    steps: StepRepo | None = None
    bff: BffRepo | None = None
    plans: PlanRepo | None = None
