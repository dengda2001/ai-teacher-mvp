"""finish_kp / next_kp / summary 测试。"""
from __future__ import annotations

import json
import unittest
from typing import Any

from domain.enums import (
    ChapterStatus,
    EventName,
    KPStatus,
    LessonEndReason,
    LessonStatus,
    MemoryKind,
    MemoryStatus,
)
from domain.repositories import Repos
from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import finish_kp, next_kp, summary


class FakeProgressRepo:
    def __init__(self, rows: list[dict[str, Any]] | None = None, chapter: dict[str, Any] | None = None) -> None:
        self.rows = rows or []
        self.chapter = chapter
        self.marked: list[tuple[int, int, KPStatus]] = []

    def mark(self, student_id: int, kp_id: int, status: KPStatus) -> None:
        self.marked.append((student_id, kp_id, status))

    def list_for_chapter(self, student_id: int, chapter_id: int) -> list[dict[str, Any]]:
        return self.rows

    def chapter_progress(self, student_id: int, chapter_id: int) -> dict[str, Any] | None:
        return self.chapter


class FakeMemoryRepo:
    def __init__(self) -> None:
        self.upserts: list[dict[str, Any]] = []

    def upsert(self, **fields: Any) -> None:
        self.upserts.append(fields)


class FakeSessionRepo:
    def __init__(self) -> None:
        self.updates: list[tuple[int, dict[str, Any]]] = []

    def update(self, lesson_session_id: int, **fields: Any) -> None:
        self.updates.append((lesson_session_id, fields))


class FakeEventRepo:
    def __init__(self) -> None:
        self.logs: list[dict[str, Any]] = []

    def list_for_lesson(self, student_id: int, lesson_session_id: int) -> list[dict[str, Any]]:
        return [row for row in self.logs if row["student_id"] == student_id
                and row["lesson_session_id"] == lesson_session_id]

    def answer(self, session: int, kp: int, verdict: int) -> None:
        self.log(student_id=2, lesson_session_id=session, name=EventName.ANSWER_SUBMITTED,
                 props=json.dumps({"kp_id": kp, "verdict": verdict}))

    def log(self, **fields: Any) -> None:
        self.logs.append(fields)


def make_repos(
    progress: FakeProgressRepo,
    *,
    memory: FakeMemoryRepo | None = None,
    sessions: FakeSessionRepo | None = None,
    events: FakeEventRepo | None = None,
) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=sessions or FakeSessionRepo(),
        progress=progress,
        items=None,
        content=None,
        answers=None,
        memory=memory or FakeMemoryRepo(),
        events=events or FakeEventRepo(),
    )


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="finish",
        purpose="finish",
    )


class FinishKpTest(unittest.TestCase):
    def test_passed_marks_progress_and_goes_next_kp(self) -> None:
        progress = FakeProgressRepo()
        memory = FakeMemoryRepo()
        cmd = finish_kp(
            {
                "tenant_id": 1,
                "student_id": 2,
                "chapter_id": 3,
                "kp_id": 4,
                "kp_outcome": int(KPStatus.PASSED),
                "strategy": 1,
                "cycle": 1,
                "explain_segments": [{"segment_id": "s1"}],
            },  # type: ignore[arg-type]
            repos=make_repos(progress, memory=memory),
            ctx=make_ctx(),
            now_ms=1000,
        )
        self.assertEqual(cmd.goto, "next_kp")
        self.assertEqual(progress.marked, [(2, 4, KPStatus.PASSED)])
        self.assertEqual(memory.upserts[0]["kind"], MemoryKind.STRATEGY_EFFECT)
        self.assertIsNone(cmd.update["explain_segments"])

    def test_invalid_outcome_raises(self) -> None:
        with self.assertRaises(ValueError):
            finish_kp(
                {
                    "tenant_id": 1,
                    "student_id": 2,
                    "chapter_id": 3,
                    "kp_id": 4,
                    "kp_outcome": None,
                },  # type: ignore[arg-type]
                repos=make_repos(FakeProgressRepo()),
                ctx=make_ctx(),
                now_ms=1000,
            )


class NextKpTest(unittest.TestCase):
    def test_pending_kp_marked_current_and_prepare(self) -> None:
        progress = FakeProgressRepo(
            [
                {"kp_id": 1, "status": KPStatus.PASSED},
                {"kp_id": 2, "status": KPStatus.PENDING},
            ]
        )
        cmd = next_kp(
            {"student_id": 2, "chapter_id": 3},  # type: ignore[arg-type]
            repos=make_repos(progress),
            ctx=make_ctx(),
        )
        self.assertEqual(cmd.goto, "prepare")
        self.assertEqual(cmd.update["kp_id"], 2)
        self.assertEqual(progress.marked, [(2, 2, KPStatus.CURRENT)])

    def test_no_pending_goes_to_summary(self) -> None:
        progress = FakeProgressRepo([{"kp_id": 1, "status": KPStatus.PASSED}])
        cmd = next_kp(
            {"student_id": 2, "chapter_id": 3},  # type: ignore[arg-type]
            repos=make_repos(progress),
            ctx=make_ctx(),
        )
        self.assertEqual(cmd.goto, "summary")
        self.assertIsNone(cmd.update["kp_id"])


    def test_next_kp_resets_strategy_and_cycle(self) -> None:
        progress = FakeProgressRepo(
            [
                {"kp_id": 1, "status": KPStatus.PASSED},
                {"kp_id": 2, "status": KPStatus.PENDING},
            ]
        )
        cmd = next_kp(
            {"student_id": 2, "chapter_id": 3, "strategy": 1, "cycle": 1},  # type: ignore[arg-type]
            repos=make_repos(progress),
            ctx=make_ctx(),
        )
        self.assertEqual(cmd.goto, "prepare")
        self.assertEqual(cmd.update["kp_id"], 2)
        self.assertEqual(cmd.update["strategy"], 0)
        self.assertEqual(cmd.update["cycle"], 0)
        self.assertEqual(progress.marked, [(2, 2, KPStatus.CURRENT)])


class SummaryTest(unittest.TestCase):
    def test_summary_prefers_recovered_answer_to_original_pending_event(self) -> None:
        progress = FakeProgressRepo([{"kp_id": 1, "status": KPStatus.PASSED, "evidence_n": 2}],
                                    chapter={"status": ChapterStatus.IN_PROGRESS})
        events = FakeEventRepo()
        events.answer(10, 1, 2)
        events.logs[0]["answer_verdict"] = 1
        summary(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 3, "lesson_session_id": 10,
             "ends_at_ms": 1000},
            repos=make_repos(progress, events=events), ctx=make_ctx(), now_ms=1500,
        )
        data = json.loads(events.logs[-1]["props"])
        self.assertEqual(data["mastered_kp_ids"], [1])
        self.assertEqual(data["unverified_kp_ids"], [])
        self.assertEqual(json.loads(events.logs[0]["props"])["verdict"], 2)

    def test_writes_lesson_summary_and_ends_session(self) -> None:
        progress = FakeProgressRepo(
            [
                {"kp_id": 1, "status": KPStatus.PASSED, "evidence_n": 2},
                {"kp_id": 2, "status": KPStatus.CURRENT, "evidence_n": 0},
            ],
            chapter={"status": ChapterStatus.IN_PROGRESS},
        )
        memory = FakeMemoryRepo()
        sessions = FakeSessionRepo()
        events = FakeEventRepo()
        events.answer(10, 1, 1)
        events.answer(10, 2, 2)  # needs_judge
        out = summary(
            {
                "tenant_id": 1,
                "student_id": 2,
                "chapter_id": 3,
                "lesson_session_id": 10,
                "ends_at_ms": 1000,
            },  # type: ignore[arg-type]
            repos=make_repos(
                progress, memory=memory, sessions=sessions, events=events
            ),
            ctx=make_ctx(),
            now_ms=1500,
        )

        self.assertFalse(out["chapter_complete"])
        self.assertIsNone(out["kp_id"])
        row = memory.upserts[0]
        self.assertEqual(row["kind"], MemoryKind.LESSON_SUMMARY)
        self.assertEqual(row["status"], MemoryStatus.CONFIRMED)
        structured = json.loads(row["structured"])
        self.assertEqual(structured["weak_kp_ids"], [])
        self.assertEqual(structured["mastered_kp_ids"], [1])
        self.assertEqual(structured["unverified_kp_ids"], [2])
        self.assertEqual(structured["chapter_progress"], {"mastered": 1, "total": 2})
        self.assertEqual(json.loads(events.logs[-1]["props"]), structured)
        self.assertEqual(structured["covered_kp_ids"], [1, 2])
        self.assertEqual(sessions.updates[0][1]["status"], LessonStatus.ENDED)
        self.assertEqual(
            sessions.updates[0][1]["ended_reason"], LessonEndReason.TIMEOUT
        )
        self.assertEqual(events.logs[-1]["name"], EventName.LESSON_TIMEOUT)
        self.assertIn("本节覆盖", out["messages"][0].content)


    def test_summary_excludes_other_lessons_and_untouched_current(self) -> None:
        progress = FakeProgressRepo(
            [
                {"kp_id": 1, "status": KPStatus.PASSED, "evidence_n": 2},
                {"kp_id": 2, "status": KPStatus.PENDING, "evidence_n": 2},
                {"kp_id": 3, "status": KPStatus.PENDING, "evidence_n": 0},
                {"kp_id": 4, "status": KPStatus.CURRENT, "evidence_n": 0},
            ],
            chapter={"status": ChapterStatus.IN_PROGRESS},
        )
        memory = FakeMemoryRepo()
        events = FakeEventRepo()
        events.answer(9, 1, 1)
        events.answer(9, 3, 0)
        events.answer(10, 2, 0)
        events.answer(10, 1, 0)  # previously passed, failed this review
        summary(
            {
                "tenant_id": 1,
                "student_id": 2,
                "chapter_id": 3,
                "lesson_session_id": 10,
                "ends_at_ms": 1000,
            },  # type: ignore[arg-type]
            repos=make_repos(progress, memory=memory, events=events),
            ctx=make_ctx(),
            now_ms=1500,
        )
        structured = json.loads(memory.upserts[0]["structured"])
        self.assertEqual(structured["weak_kp_ids"], [1, 2])
        self.assertEqual(structured["covered_kp_ids"], [1, 2])
        self.assertEqual(structured["mastered_kp_ids"], [])

    def test_two_lessons_have_distinct_coverage_and_frozen_counts(self) -> None:
        progress = FakeProgressRepo([
            {"kp_id": 1, "status": KPStatus.PASSED},
            {"kp_id": 2, "status": KPStatus.PASSED},
            {"kp_id": 3, "status": KPStatus.PENDING},
        ])
        memory = FakeMemoryRepo()
        events = FakeEventRepo()
        repos = make_repos(progress, memory=memory, events=events)
        for session, kps in [(10, [1, 2]), (11, [3])]:
            for kp in kps:
                progress.rows[kp - 1]["status"] = KPStatus.PASSED
                events.answer(session, kp, 1)
            summary(
                {"tenant_id": 1, "student_id": 2, "chapter_id": 3, "lesson_session_id": session},
                repos=repos, ctx=make_ctx(), now_ms=1500,
            )
        first, second = [json.loads(row["structured"]) for row in memory.upserts]
        self.assertEqual(first["covered_kp_ids"], [1, 2])
        self.assertEqual(first["chapter_progress"], {"mastered": 2, "total": 3})
        self.assertEqual(second["covered_kp_ids"], [3])
        self.assertEqual(second["mastered_kp_ids"], [3])
        self.assertEqual(second["chapter_progress"], {"mastered": 3, "total": 3})

    def test_memory_failure_does_not_prevent_session_finish(self) -> None:
        class FailingMemory(FakeMemoryRepo):
            def upsert(self, **fields: Any) -> None:
                raise RuntimeError("memory down")

        progress = FakeProgressRepo(
            [{"kp_id": 1, "status": KPStatus.PASSED, "evidence_n": 2}],
            chapter={"status": ChapterStatus.IN_PROGRESS},
        )
        sessions = FakeSessionRepo()
        events = FakeEventRepo()
        out = summary(
            {
                "tenant_id": 1,
                "student_id": 2,
                "chapter_id": 3,
                "lesson_session_id": 10,
                "ends_at_ms": 1000,
            },  # type: ignore[arg-type]
            repos=make_repos(progress, memory=FailingMemory(), sessions=sessions, events=events),
            ctx=make_ctx(),
            now_ms=1500,
        )
        self.assertFalse(out["chapter_complete"])
        self.assertEqual(sessions.updates[0][1]["status"], LessonStatus.ENDED)
        self.assertEqual(events.logs[-1]["name"], EventName.LESSON_TIMEOUT)


if __name__ == "__main__":
    unittest.main()
