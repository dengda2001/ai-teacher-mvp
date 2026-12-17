"""begin 节点测试：用 FakeRepos，不依赖真实数据库。"""
from __future__ import annotations

import unittest
from typing import Any

from domain.enums import ChapterStatus
from domain.repositories import Repos
from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import begin, time_check


class FakeSessionRepo:
    """只实现 begin 用到的两个方法。"""

    def __init__(self, session: dict[str, Any] | None) -> None:
        self.session = session
        self.expire_calls: list[tuple[int, int]] = []

    def expire_stale(self, now_ms: int, grace_s: int = 60) -> int:
        self.expire_calls.append((now_ms, grace_s))
        return 0

    def get_active(self, student_id: int, chapter_id: int) -> dict[str, Any] | None:
        return self.session


class FakeProgressRepo:
    """只实现 begin 用到的 chapter_progress。"""

    def __init__(self, row: dict[str, Any] | None) -> None:
        self.row = row
        self.calls: list[tuple[int, int]] = []

    def chapter_progress(self, student_id: int, chapter_id: int) -> dict[str, Any] | None:
        self.calls.append((student_id, chapter_id))
        return self.row


def make_repos(session: FakeSessionRepo, progress: FakeProgressRepo) -> Repos:
    """begin 只使用 sessions/progress；其余 repo 传 None 即可。"""
    return Repos(  # type: ignore[arg-type]
        sessions=session,
        progress=progress,
        items=None,
        content=None,
        answers=None,
        memory=None,
        events=None,
    )


def make_ctx(session_id: int = 10) -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id=f"2:1:{session_id}",
        lesson_session_id=session_id,
        kp_id=None,
        step="begin",
        purpose="begin",
    )


class BeginTest(unittest.TestCase):
    def test_active_session_and_defaults(self) -> None:
        session = {
            "id": 10,
            "ends_at": 1_700_000_000_000,
            "started_at": 1_699_999_997_600,
            "time_budget_s": 2400,
        }
        sessions = FakeSessionRepo(session)
        progress = FakeProgressRepo({"status": ChapterStatus.IN_PROGRESS})
        state = {"student_id": 2, "chapter_id": 1}

        out = begin(
            state,  # type: ignore[arg-type]
            repos=make_repos(sessions, progress),
            ctx=make_ctx(),
            now_ms=1_700_000_000_000,
        )

        self.assertEqual(out["lesson_session_id"], 10)
        self.assertEqual(out["ends_at_ms"], 1_700_000_000_000)
        self.assertFalse(out["chapter_complete"])
        self.assertFalse(out["review_done"])
        self.assertEqual(out["review_items"], [])
        self.assertEqual(out["hint_level"], 0)
        self.assertEqual(out["context_pack"], {})
        # strategy/cycle 由 prepare 初始化，begin 不越权设置
        self.assertNotIn("strategy", out)
        # 有 active 时先加载，不调用 expire_stale（避免静默过期待结算课次）。
        self.assertEqual(sessions.expire_calls, [])
        self.assertEqual(progress.calls, [(2, 1)])
        self.assertIsNone(out["review_result"])

    def test_no_active_session_raises(self) -> None:
        sessions = FakeSessionRepo(None)
        progress = FakeProgressRepo(None)

        with self.assertRaises(RuntimeError):
            begin(
                {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
                repos=make_repos(sessions, progress),
                ctx=make_ctx(),
                now_ms=1_700_000_000_000,
            )

        self.assertEqual(len(sessions.expire_calls), 1)

    def test_chapter_complete_and_resume_keeps_existing_state(self) -> None:
        session = {"id": 10, "ends_at": 1_700_000_000_000, "time_budget_s": 2400}
        sessions = FakeSessionRepo(session)
        progress = FakeProgressRepo({"status": ChapterStatus.MASTERED})
        state = {
            "student_id": 2,
            "chapter_id": 1,
            "review_done": True,          # 已有状态：不能被默认值覆盖
            "hint_level": 2,
            "submission": {"answer": "x"},
        }

        out = begin(
            state,  # type: ignore[arg-type]
            repos=make_repos(sessions, progress),
            ctx=make_ctx(),
            now_ms=1_700_000_000_000,
        )

        self.assertTrue(out["chapter_complete"])
        self.assertNotIn("review_done", out)  # 已存在，不重复返回
        self.assertNotIn("hint_level", out)
        self.assertNotIn("submission", out)

    def test_ends_at_falls_back_to_started_at_plus_budget(self) -> None:
        session = {
            "id": 10,
            "started_at": 1_700_000_000,  # 秒
            "time_budget_s": 2400,
        }
        sessions = FakeSessionRepo(session)
        progress = FakeProgressRepo({"status": ChapterStatus.IN_PROGRESS})

        out = begin(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(sessions, progress),
            ctx=make_ctx(),
            now_ms=1_700_000_000_000,
        )

        self.assertEqual(out["ends_at_ms"], 1_700_000_000_000 + 2400 * 1000)

    def test_missing_student_id_raises(self) -> None:
        sessions = FakeSessionRepo({"id": 10, "ends_at": 1, "time_budget_s": 2400})
        progress = FakeProgressRepo(None)

        with self.assertRaises(ValueError):
            begin(
                {"chapter_id": 1},  # type: ignore[arg-type]
                repos=make_repos(sessions, progress),
                ctx=make_ctx(),
                now_ms=1_700_000_000_000,
            )


class TimeCheckTest(unittest.TestCase):
    def test_no_deadline_means_has_time(self) -> None:
        self.assertTrue(time_check({}, now_ms=100))  # type: ignore[arg-type]

    def test_has_time_before_deadline(self) -> None:
        self.assertTrue(time_check({"ends_at_ms": 1000}, now_ms=999))  # type: ignore[arg-type]

    def test_time_up_at_or_after_deadline(self) -> None:
        self.assertFalse(time_check({"ends_at_ms": 1000}, now_ms=1000))  # type: ignore[arg-type]
        self.assertFalse(time_check({"ends_at_ms": 1000}, now_ms=1001))  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
