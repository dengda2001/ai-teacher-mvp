"""prepare 节点测试：用 FakeRepos，不依赖真实数据库。"""
from __future__ import annotations

import unittest
from typing import Any

from domain.enums import AssessmentMode, ItemPurpose, KPStatus
from domain.repositories import Repos
from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import prepare


class FakeProgressRepo:
    def __init__(
        self,
        rows: list[dict[str, Any]],
        seed_rows: list[dict[str, Any]] | None = None,
    ) -> None:
        self.rows = rows
        self.seed_rows = seed_rows or []
        self.seeded = False
        self.marked: list[tuple[int, int, KPStatus]] = []

    def list_for_chapter(self, student_id: int, chapter_id: int) -> list[dict[str, Any]]:
        return self.rows

    def seed_for_chapter(self, student_id: int, chapter_id: int) -> None:
        self.seeded = True
        self.rows = self.seed_rows

    def mark(self, student_id: int, kp_id: int, status: KPStatus) -> None:
        self.marked.append((student_id, kp_id, status))
        for row in self.rows:
            if row.get("kp_id") == kp_id:
                if status == KPStatus.CURRENT:
                    for other in self.rows:
                        if other is not row and other.get("status") == KPStatus.CURRENT:
                            other["status"] = KPStatus.PENDING
                row["status"] = status
                row["state_version"] = int(row.get("state_version", 0) or 0) + 1
                break


class FakeContentRepo:
    def __init__(self, kp: dict[str, Any] | None) -> None:
        self._kp = kp
        self.block_calls: list[int] = []

    def kp(self, kp_id: int) -> dict[str, Any] | None:
        return self._kp

    def subject(self, chapter_id: int) -> dict[str, Any]:
        return {"code": "physics", "name": "Physics"}

    def blocks(self, kp_id: int) -> list[dict[str, Any]]:
        self.block_calls.append(kp_id)
        return [{"id": 101, "kp_id": kp_id, "text": "block"}]

    def equations(self, kp_id: int) -> list[dict[str, Any]]:
        return [{"id": 201, "kp_id": kp_id, "latex": "P=IV"}]

    def visuals(self, kp_id: int) -> list[dict[str, Any]]:
        return [{"id": 301, "kp_id": kp_id, "kind": "diagram"}]


class FakeItemRepo:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items

    def approved_for_kp(
        self, kp_id: int, purpose: ItemPurpose | None = None
    ) -> list[dict[str, Any]]:
        return [row for row in self.items if purpose is None or row.get("purpose") == purpose]


class FakeMemoryRepo:
    def __init__(self, entries: list[dict[str, Any]]) -> None:
        self.entries = entries
        self.calls: list[tuple[int, int]] = []

    def load_pack(self, student_id: int, kp_id: int | None, limit: int = 10) -> list[dict[str, Any]]:
        self.calls.append((student_id, int(kp_id or 0)))
        return self.entries


def make_repos(
    progress: FakeProgressRepo,
    content: FakeContentRepo,
    items: FakeItemRepo,
    memory: FakeMemoryRepo,
) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=progress,
        items=items,
        content=content,
        answers=None,
        memory=memory,
        events=None,
    )


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=None,
        step="prepare",
        purpose="prepare",
    )


class PrepareTest(unittest.TestCase):
    def test_selects_current_kp_and_builds_context(self) -> None:
        rows = [
            {"kp_id": 1, "status": KPStatus.PENDING},
            {"kp_id": 2, "status": KPStatus.CURRENT},
        ]
        kp = {
            "id": 2,
            "title": "Heat",
            "assessment_mode": AssessmentMode.EVIDENCE,
            "threshold": 0.75,
            "min_evidence": 2,
        }
        items = [
            {
                "item_version_id": 11,
                "purpose": ItemPurpose.EXAMPLE,
                "stem": "example",
                "answer": "secret",
                "solution_steps": "secret steps",
                "explanation": "secret explanation",
            },
            {
                "item_version_id": 12,
                "purpose": ItemPurpose.PRACTICE,
                "stem": "practice",
                "answer_spec": "{}",
                "solution_steps": "secret steps",
            },
        ]
        progress = FakeProgressRepo(rows)
        content = FakeContentRepo(kp)
        items_repo = FakeItemRepo(items)
        memory = FakeMemoryRepo([{"kind": 0, "content": "confuses heat and temperature"}])

        out = prepare(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(progress, content, items_repo, memory),
            ctx=make_ctx(),
        )

        self.assertEqual(out["kp_id"], 2)
        self.assertEqual(out["strategy"], 0)
        self.assertEqual(out["cycle"], 0)
        self.assertEqual(out["answer_attempt"], 1)
        self.assertEqual(out["assessment_mode"], AssessmentMode.EVIDENCE)
        self.assertEqual(out["threshold"], 0.75)
        self.assertEqual(out["min_evidence"], 2)
        self.assertEqual(out["context_pack"]["kp"]["id"], 2)
        self.assertEqual(out["context_pack"]["subject"]["code"], "physics")
        self.assertEqual(out["context_pack"]["blocks"][0]["id"], 101)
        self.assertEqual(out["context_pack"]["equations"][0]["id"], 201)
        self.assertEqual(out["context_pack"]["visuals"][0]["id"], 301)
        self.assertEqual(out["context_pack"]["examples"][0]["item_version_id"], 11)
        self.assertEqual(out["context_pack"]["practice_items"][0]["item_version_id"], 12)
        # context 里不能出现答案/解法
        self.assertNotIn("answer", out["context_pack"]["examples"][0])
        self.assertNotIn("solution_steps", out["context_pack"]["examples"][0])
        self.assertNotIn("explanation", out["context_pack"]["examples"][0])
        self.assertNotIn("answer_spec", out["context_pack"]["practice_items"][0])
        self.assertNotIn("solution_steps", out["context_pack"]["practice_items"][0])
        self.assertEqual(out["memory_pack"]["kp_id"], 2)
        self.assertEqual(memory.calls, [(2, 2)])
        self.assertEqual(content.block_calls, [2])

    def test_same_kp_preserves_strategy_and_cycle(self) -> None:
        rows = [{"kp_id": 2, "status": KPStatus.CURRENT}]
        kp = {"id": 2, "assessment_mode": AssessmentMode.EVIDENCE, "threshold": 0.8, "min_evidence": 3}
        out = prepare(
            {  # type: ignore[arg-type]
                "student_id": 2,
                "chapter_id": 1,
                "kp_id": 2,
                "strategy": 2,
                "cycle": 1,
            },
            repos=make_repos(
                FakeProgressRepo(rows),
                FakeContentRepo(kp),
                FakeItemRepo([]),
                FakeMemoryRepo([]),
            ),
            ctx=make_ctx(),
        )
        self.assertEqual(out["strategy"], 2)
        self.assertEqual(out["cycle"], 1)
        self.assertEqual(out["answer_attempt"], 1)  # 新题从 1 开始

    def test_new_kp_resets_strategy_and_cycle(self) -> None:
        rows = [{"kp_id": 2, "status": KPStatus.CURRENT}]
        kp = {"id": 2, "assessment_mode": AssessmentMode.EVIDENCE, "threshold": 0.8, "min_evidence": 3}
        out = prepare(
            {  # type: ignore[arg-type]
                "student_id": 2,
                "chapter_id": 1,
                "kp_id": 1,
                "strategy": 2,
                "cycle": 1,
            },
            repos=make_repos(
                FakeProgressRepo(rows),
                FakeContentRepo(kp),
                FakeItemRepo([]),
                FakeMemoryRepo([]),
            ),
            ctx=make_ctx(),
        )
        self.assertEqual(out["strategy"], 0)
        self.assertEqual(out["cycle"], 0)

    def test_seeds_progress_when_empty(self) -> None:
        seeded = [{"kp_id": 1, "status": KPStatus.CURRENT}]
        kp = {"id": 1, "assessment_mode": AssessmentMode.EXPLANATION_ONLY, "threshold": 0.0, "min_evidence": 0}
        progress = FakeProgressRepo([], seed_rows=seeded)
        out = prepare(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(progress, FakeContentRepo(kp), FakeItemRepo([]), FakeMemoryRepo([])),
            ctx=make_ctx(),
        )
        self.assertTrue(progress.seeded)
        self.assertEqual(out["kp_id"], 1)

    def test_no_selectable_kp_returns_none(self) -> None:
        rows = [{"kp_id": 1, "status": KPStatus.PASSED}, {"kp_id": 2, "status": KPStatus.ABANDONED}]
        out = prepare(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(
                FakeProgressRepo(rows),
                FakeContentRepo(None),
                FakeItemRepo([]),
                FakeMemoryRepo([]),
            ),
            ctx=make_ctx(),
        )
        self.assertIsNone(out["kp_id"])
        self.assertEqual(out["context_pack"], {})

    def test_missing_kp_content_raises(self) -> None:
        rows = [{"kp_id": 1, "status": KPStatus.CURRENT}]
        with self.assertRaises(RuntimeError):
            prepare(
                {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
                repos=make_repos(
                    FakeProgressRepo(rows),
                    FakeContentRepo(None),
                    FakeItemRepo([]),
                    FakeMemoryRepo([]),
                ),
                ctx=make_ctx(),
            )


    def test_first_pending_is_marked_current(self) -> None:
        rows = [
            {"kp_id": 1, "status": KPStatus.PENDING},
            {"kp_id": 2, "status": KPStatus.PENDING},
        ]
        progress = FakeProgressRepo(rows)
        kp = {"id": 1, "assessment_mode": AssessmentMode.EVIDENCE, "threshold": 0.75, "min_evidence": 2}
        out = prepare(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(progress, FakeContentRepo(kp), FakeItemRepo([]), FakeMemoryRepo([])),
            ctx=make_ctx(),
        )
        self.assertEqual(out["kp_id"], 1)
        self.assertEqual(progress.marked, [(2, 1, KPStatus.CURRENT)])
        self.assertEqual(rows[0]["status"], KPStatus.CURRENT)
        self.assertEqual(rows[0]["state_version"], 1)

    def test_existing_current_is_not_remarked(self) -> None:
        rows = [{"kp_id": 1, "status": KPStatus.CURRENT}]
        progress = FakeProgressRepo(rows)
        kp = {"id": 1, "assessment_mode": AssessmentMode.EVIDENCE, "threshold": 0.75, "min_evidence": 2}
        out = prepare(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(progress, FakeContentRepo(kp), FakeItemRepo([]), FakeMemoryRepo([])),
            ctx=make_ctx(),
        )
        self.assertEqual(out["kp_id"], 1)
        self.assertEqual(progress.marked, [])

    def test_wanted_pending_takes_precedence_and_marks_current(self) -> None:
        rows = [
            {"kp_id": 1, "status": KPStatus.PENDING},
            {"kp_id": 2, "status": KPStatus.CURRENT},
        ]
        progress = FakeProgressRepo(rows)
        kp = {"id": 1, "assessment_mode": AssessmentMode.EVIDENCE, "threshold": 0.75, "min_evidence": 2}
        out = prepare(
            {"student_id": 2, "chapter_id": 1, "kp_id": 1},  # type: ignore[arg-type]
            repos=make_repos(progress, FakeContentRepo(kp), FakeItemRepo([]), FakeMemoryRepo([])),
            ctx=make_ctx(),
        )
        self.assertEqual(out["kp_id"], 1)
        self.assertEqual(progress.marked, [(2, 1, KPStatus.CURRENT)])
        self.assertEqual(rows[0]["status"], KPStatus.CURRENT)
        self.assertEqual(rows[1]["status"], KPStatus.PENDING)

    def test_missing_wanted_kp_falls_back_and_marks(self) -> None:
        rows = [{"kp_id": 1, "status": KPStatus.PENDING}]
        progress = FakeProgressRepo(rows)
        kp = {"id": 1, "assessment_mode": AssessmentMode.EVIDENCE, "threshold": 0.75, "min_evidence": 2}
        out = prepare(
            {"student_id": 2, "chapter_id": 1, "kp_id": 999},  # type: ignore[arg-type]
            repos=make_repos(progress, FakeContentRepo(kp), FakeItemRepo([]), FakeMemoryRepo([])),
            ctx=make_ctx(),
        )
        self.assertEqual(out["kp_id"], 1)
        self.assertEqual(progress.marked, [(2, 1, KPStatus.CURRENT)])

    def test_missing_content_does_not_mark(self) -> None:
        rows = [{"kp_id": 1, "status": KPStatus.PENDING}]
        progress = FakeProgressRepo(rows)
        with self.assertRaises(RuntimeError):
            prepare(
                {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
                repos=make_repos(progress, FakeContentRepo(None), FakeItemRepo([]), FakeMemoryRepo([])),
                ctx=make_ctx(),
            )
        self.assertEqual(progress.marked, [])

    def test_reentry_does_not_double_mark(self) -> None:
        rows = [{"kp_id": 1, "status": KPStatus.PENDING}]
        progress = FakeProgressRepo(rows)
        kp = {"id": 1, "assessment_mode": AssessmentMode.EVIDENCE, "threshold": 0.75, "min_evidence": 2}
        repos = make_repos(progress, FakeContentRepo(kp), FakeItemRepo([]), FakeMemoryRepo([]))
        prepare({"student_id": 2, "chapter_id": 1}, repos=repos, ctx=make_ctx())
        prepare({"student_id": 2, "chapter_id": 1, "kp_id": 1}, repos=repos, ctx=make_ctx())
        self.assertEqual(progress.marked, [(2, 1, KPStatus.CURRENT)])


    def test_current_kp_across_lesson_restores_cycle_and_strategy(self) -> None:
        rows = [
            {
                "kp_id": 1,
                "status": KPStatus.CURRENT,
                "cycle": 1,
                "strategy": 1,
            }
        ]
        progress = FakeProgressRepo(rows)
        kp = {"id": 1, "assessment_mode": AssessmentMode.EVIDENCE, "threshold": 0.75, "min_evidence": 2}
        out = prepare(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(progress, FakeContentRepo(kp), FakeItemRepo([]), FakeMemoryRepo([])),
            ctx=make_ctx(),
        )
        self.assertEqual(out["kp_id"], 1)
        self.assertEqual(out["strategy"], 1)
        self.assertEqual(out["cycle"], 1)
        self.assertEqual(progress.marked, [])


if __name__ == "__main__":
    unittest.main()
