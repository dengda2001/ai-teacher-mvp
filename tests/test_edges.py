"""条件边路由函数测试：纯 state → 下一节点名。"""
from __future__ import annotations

import unittest

from runtime.teaching.edges import route_after_begin, route_after_prepare


class RouteAfterBeginTest(unittest.TestCase):
    def test_chapter_complete_goes_to_summary(self) -> None:
        state = {"chapter_complete": True, "ends_at_ms": 10_000}
        self.assertEqual(route_after_begin(state, now_ms=1_000), "summary")  # type: ignore[arg-type]

    def test_time_up_goes_to_summary(self) -> None:
        state = {"chapter_complete": False, "ends_at_ms": 1_000}
        self.assertEqual(route_after_begin(state, now_ms=1_000), "summary")  # type: ignore[arg-type]

    def test_normal_goes_to_prepare(self) -> None:
        state = {"chapter_complete": False, "ends_at_ms": 2_000}
        self.assertEqual(route_after_begin(state, now_ms=1_000), "prepare")  # type: ignore[arg-type]


class RouteAfterPrepareTest(unittest.TestCase):
    def test_no_kp_goes_to_summary(self) -> None:
        state = {"kp_id": None, "ends_at_ms": 2_000}
        self.assertEqual(route_after_prepare(state, now_ms=1_000), "summary")  # type: ignore[arg-type]

    def test_time_up_goes_to_summary(self) -> None:
        state = {"kp_id": 1, "ends_at_ms": 1_000}
        self.assertEqual(route_after_prepare(state, now_ms=1_000), "summary")  # type: ignore[arg-type]

    def test_not_reviewed_starts_review_and_plan_in_parallel(self) -> None:
        state = {"kp_id": 1, "review_done": False, "ends_at_ms": 2_000}
        self.assertEqual(
            route_after_prepare(state, now_ms=1_000),  # type: ignore[arg-type]
            ["review_prev", "explain_plan"],
        )

    def test_reviewed_still_fans_out_but_review_prev_skips(self) -> None:
        state = {"kp_id": 1, "review_done": True, "ends_at_ms": 2_000}
        self.assertEqual(
            route_after_prepare(state, now_ms=1_000),  # type: ignore[arg-type]
            ["review_prev", "explain_plan"],
        )


if __name__ == "__main__":
    unittest.main()
