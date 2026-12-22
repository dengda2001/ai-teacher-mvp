"""review_prev 节点测试：从 lesson_summary.weak_kp_ids 选复习题。"""
from __future__ import annotations

import unittest
from typing import Any

from domain.enums import ItemPurpose, MemoryKind
from domain.repositories import Repos
from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import review_prev


class FakeMemoryRepo:
    def __init__(self, entries: list[dict[str, Any]]) -> None:
        self.entries = entries
        self.calls: list[tuple[int, int | None, int]] = []

    def load_pack(
        self, student_id: int, kp_id: int | None, limit: int = 10, *, chapter_id: int | None = None
    ) -> list[dict[str, Any]]:
        self.calls.append((student_id, chapter_id, limit))
        return self.entries


class FakeItemRepo:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items
        self.calls: list[tuple[int, ItemPurpose | None]] = []

    def approved_for_chapter(
        self, chapter_id: int, purpose: ItemPurpose | None = None
    ) -> list[dict[str, Any]]:
        self.calls.append((chapter_id, purpose))
        return [
            row
            for row in self.items
            if purpose is None or row.get("purpose") == purpose
        ]


def make_repos(memory: FakeMemoryRepo, items: FakeItemRepo) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=None,
        items=items,
        content=None,
        answers=None,
        memory=memory,
        events=None,
    )


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="review_prev",
        purpose="review_prev",
    )


def lesson_summary(structured: dict[str, Any], *, last_seen_at: int = 100) -> dict[str, Any]:
    return {
        "kind": MemoryKind.LESSON_SUMMARY,
        "structured": structured,
        "last_seen_at": last_seen_at,
    }


def practice_item(version_id: int, kp_id: int) -> dict[str, Any]:
    return {
        "item_version_id": version_id,
        "knowledge_point_id": kp_id,
        "purpose": ItemPurpose.PRACTICE,
    }


class ReviewPrevTest(unittest.TestCase):
    def test_no_summary_skips_review(self) -> None:
        memory = FakeMemoryRepo([])
        items = FakeItemRepo([])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
        )
        self.assertEqual(memory.calls, [(2, 1, 20)])
        self.assertTrue(out["review_done"])
        self.assertEqual(out["review_items"], [])

    def test_selects_two_items_from_weak_kp_order(self) -> None:
        memory = FakeMemoryRepo([lesson_summary({"weak_kp_ids": [2, 1]})])
        items = FakeItemRepo([practice_item(11, 1), practice_item(21, 2)])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
            now_ms=1000,
        )
        self.assertFalse(out["review_done"])
        self.assertEqual(out["review_items"], [21, 11])
        self.assertEqual(out["review_index"], 0)
        self.assertEqual(out["review_deadline_ms"], 1000 + 5 * 60 * 1000)

    def test_parses_structured_json_and_dict_weak_points(self) -> None:
        memory = FakeMemoryRepo(
            [
                lesson_summary(
                    '{"weak_points": [{"kp_id": 1, "reason": "sign error"}]}'
                )
            ]
        )
        items = FakeItemRepo([practice_item(11, 1), practice_item(12, 1)])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
        )
        self.assertEqual(out["review_items"], [11, 12])

    def test_no_weak_kp_skips_review(self) -> None:
        memory = FakeMemoryRepo([lesson_summary({"covered_kp_ids": [1, 2]})])
        items = FakeItemRepo([practice_item(11, 1)])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
        )
        self.assertTrue(out["review_done"])
        self.assertEqual(out["review_items"], [])

    def test_no_matching_items_skips_review(self) -> None:
        memory = FakeMemoryRepo([lesson_summary({"weak_kp_ids": [9]})])
        items = FakeItemRepo([practice_item(11, 1)])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
        )
        self.assertTrue(out["review_done"])
        self.assertEqual(out["review_items"], [])

    def test_one_item_is_allowed(self) -> None:
        memory = FakeMemoryRepo([lesson_summary({"weak_kp_ids": [1]})])
        items = FakeItemRepo([practice_item(11, 1)])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
        )
        self.assertFalse(out["review_done"])
        self.assertEqual(out["review_items"], [11])

    def test_uses_latest_summary(self) -> None:
        memory = FakeMemoryRepo(
            [
                lesson_summary({"weak_kp_ids": [1]}, last_seen_at=100),
                lesson_summary({"weak_kp_ids": [2]}, last_seen_at=200),
            ]
        )
        items = FakeItemRepo([practice_item(11, 1), practice_item(21, 2)])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
        )
        self.assertEqual(out["review_items"], [21])


    def test_excludes_current_kp_from_review(self) -> None:
        memory = FakeMemoryRepo([lesson_summary({"weak_kp_ids": [1, 2]})])
        items = FakeItemRepo([practice_item(11, 1), practice_item(21, 2)])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1, "kp_id": 1},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
            now_ms=1000,
        )
        self.assertFalse(out["review_done"])
        self.assertEqual(out["review_items"], [21])

    def test_current_kp_only_skips_review(self) -> None:
        memory = FakeMemoryRepo([lesson_summary({"weak_kp_ids": [1]})])
        items = FakeItemRepo([practice_item(11, 1), practice_item(12, 1)])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1, "kp_id": 1},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
            now_ms=1000,
        )
        self.assertTrue(out["review_done"])
        self.assertEqual(out["review_items"], [])

    def test_review_deadline_capped_by_lesson_end(self) -> None:
        memory = FakeMemoryRepo([lesson_summary({"weak_kp_ids": [1]})])
        items = FakeItemRepo([practice_item(11, 1)])
        out = review_prev(
            {"student_id": 2, "chapter_id": 1, "ends_at_ms": 70_000},  # type: ignore[arg-type]
            repos=make_repos(memory, items),
            ctx=make_ctx(),
            now_ms=10_000,
        )
        self.assertEqual(out["review_deadline_ms"], 70_000)


if __name__ == "__main__":
    unittest.main()
