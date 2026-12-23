"""explain_plan 测试：LLM plan 校验 + 确定性 fallback。"""
from __future__ import annotations

import unittest
from typing import Any

from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import explain_plan


class FakePlanner:
    def __init__(self, segments: Any, *, fail: bool = False) -> None:
        self.segments = segments
        self.fail = fail
        self.seen: dict[str, Any] | None = None

    def plan_segments(
        self,
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        strategy: int,
    ) -> list[dict[str, Any]]:
        self.seen = state
        if self.fail:
            raise RuntimeError("planner timeout")
        return self.segments


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="explain_plan",
        purpose="explain_plan",
    )


def make_state() -> dict[str, Any]:
    return {
        "student_id": 2,
        "chapter_id": 1,
        "kp_id": 1,
        "strategy": 0,
        "context_pack": {
            "subject": {"code": "physics"},
            "kp": {"id": 1, "title": "Heat"},
            "blocks": [
                {"id": 1, "title": "Heat"},
                {"id": 2, "title": "Temperature"},
                {"id": 3, "title": "Formula"},
            ],
            "equations": [],
            "visuals": [],
        },
    }


class ExplainPlanTest(unittest.TestCase):
    def test_valid_llm_plan_is_used(self) -> None:
        planner = FakePlanner(
            [
                {"segment_id": "s1", "title": "A", "block_ids": [1, 2]},
                {"segment_id": "s2", "title": "B", "block_ids": [3]},
            ]
        )
        out = explain_plan(
            make_state(),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            planner=planner,  # type: ignore[arg-type]
        )
        self.assertEqual(len(out["explain_segments"]), 2)
        self.assertEqual(out["explain_segments"][1]["block_ids"], [3])
        self.assertEqual(out["explain_index"], 0)

    def test_missing_block_falls_back(self) -> None:
        planner = FakePlanner(
            [{"segment_id": "s1", "title": "A", "block_ids": [1]}]
        )
        out = explain_plan(
            make_state(),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            planner=planner,  # type: ignore[arg-type]
        )
        # fallback 覆盖全部 3 个 block，分 2 段
        self.assertEqual(
            [segment["block_ids"] for segment in out["explain_segments"]],
            [[1, 2], [3]],
        )

    def test_planner_failure_falls_back(self) -> None:
        out = explain_plan(
            make_state(),  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            planner=FakePlanner([], fail=True),  # type: ignore[arg-type]
        )
        self.assertEqual(len(out["explain_segments"]), 2)

    def test_existing_plan_is_not_replanned(self) -> None:
        state = make_state()
        state["explain_plan_key"] = "1:0:0"
        state["explain_segments"] = [
            {"segment_id": "s1", "title": "A", "block_ids": [1, 2, 3]}
        ]
        planner = FakePlanner([], fail=True)
        out = explain_plan(
            state,  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            planner=planner,  # type: ignore[arg-type]
        )
        self.assertEqual(out, {})
        self.assertIsNone(planner.seen)

    def test_no_blocks_returns_one_empty_segment(self) -> None:
        state = make_state()
        state["context_pack"]["blocks"] = []
        out = explain_plan(
            state,  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            planner=FakePlanner([]),  # type: ignore[arg-type]
        )
        self.assertEqual(len(out["explain_segments"]), 1)
        self.assertEqual(out["explain_segments"][0]["block_ids"], [])

    def test_thin_plan_segments_merge_with_adjacent_content(self) -> None:
        state = make_state()
        state["context_pack"]["blocks"] = [
            {"id": 1, "title": "Part 03", "text": "Part 03"},
            {"id": 2, "title": "Heading", "text": "Current, voltage, and a hot filament"},
            {"id": 3, "title": "Statement", "text": "Temperature changes the resistance of a metal filament."},
            {"id": 4, "title": "Bullets", "text": "An ohmic conductor obeys Ohm's law at constant temperature. " * 8},
            {"id": 5, "title": "Experiment", "text": "Experiment: measure the bulb’s current and voltage"},
            {"id": 6, "title": "Safety", "text": "Safety: Use a low-voltage supply and stay within the bulb rating. Let the bulb cool before you touch it."},
            {"id": 7, "title": "Steps", "text": "With the switch open, connect the fixed low-voltage DC supply, switch, rheostat, ammeter and filament bulb in series. " * 6},
        ]
        planner = FakePlanner(
            [
                {"segment_id": "2:s1", "title": "引入", "block_ids": [1, 2, 3]},
                {"segment_id": "2:s2", "title": "伏安特性", "block_ids": [4]},
                {"segment_id": "2:s3", "title": "实验要点", "block_ids": [5, 6]},
                {"segment_id": "2:s4", "title": "接线步骤", "block_ids": [7]},
            ]
        )
        out = explain_plan(
            state,  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            planner=planner,  # type: ignore[arg-type]
        )
        segments = out["explain_segments"]
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0]["block_ids"], [1, 2, 3, 4])
        self.assertEqual(segments[1]["block_ids"], [5, 6, 7])
        self.assertEqual(segments[0]["segment_id"], "2:s2")
        self.assertEqual(segments[1]["segment_id"], "2:s4")

    def test_thin_last_segment_merges_into_previous(self) -> None:
        state = make_state()
        state["context_pack"]["blocks"] = [
            {"id": 1, "text": "A substantial teaching block with enough content to stand alone. " * 5},
            {"id": 2, "text": "Short closing line."},
        ]
        planner = FakePlanner(
            [
                {"segment_id": "s1", "title": "主体", "block_ids": [1]},
                {"segment_id": "s2", "title": "结尾", "block_ids": [2]},
            ]
        )
        out = explain_plan(
            state,  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            planner=planner,  # type: ignore[arg-type]
        )
        self.assertEqual(len(out["explain_segments"]), 1)
        self.assertEqual(out["explain_segments"][0]["block_ids"], [1, 2])
        self.assertEqual(out["explain_segments"][0]["segment_id"], "s1")

    def test_thin_last_segment_kept_when_merging_would_make_huge_segment(self) -> None:
        state = make_state()
        state["context_pack"]["blocks"] = [
            {"id": 1, "text": "A substantial teaching block with enough content to stand alone. " * 12},
            {"id": 2, "text": "Short closing line."},
        ]
        planner = FakePlanner(
            [
                {"segment_id": "s1", "title": "主体", "block_ids": [1]},
                {"segment_id": "s2", "title": "结尾", "block_ids": [2]},
            ]
        )
        out = explain_plan(
            state,  # type: ignore[arg-type]
            repos=None,  # type: ignore[arg-type]
            ctx=make_ctx(),
            planner=planner,  # type: ignore[arg-type]
        )
        self.assertEqual(len(out["explain_segments"]), 2)


if __name__ == "__main__":
    unittest.main()
