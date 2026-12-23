"""decide 节点测试：纯代码路由。"""
from __future__ import annotations

import unittest
from typing import Any

from domain.enums import KPStatus, Verdict
from domain.repositories import Repos
from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import decide


class FakeItemRepo:
    def __init__(self, versions: list[int]) -> None:
        self.versions = versions

    def approved_for_kp(self, kp_id: int, purpose: Any = None) -> list[dict[str, Any]]:
        return [{"item_version_id": version} for version in self.versions]


class FakeAnswerRepo:
    def __init__(self, rows: list[dict[str, Any]] | None = None) -> None:
        self.rows = rows or []

    def list_for_kp(
        self, student_id: int, kp_id: int, cycle: int | None = None
    ) -> list[dict[str, Any]]:
        return self.rows


def make_repos(
    versions: list[int] | None = None,
    rows: list[dict[str, Any]] | None = None,
) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=None,
        items=FakeItemRepo(versions or [11, 12]),
        content=None,
        answers=FakeAnswerRepo(rows),
        memory=None,
        events=None,
    )


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="decide",
        purpose="decide",
    )


def make_state(**overrides: Any) -> dict[str, Any]:
    state = {
        "student_id": 2,
        "kp_id": 1,
        "cycle": 0,
        "strategy": 0,
        "assessment_mode": 0,
        "threshold": 0.75,
        "min_evidence": 2,
        "ends_at_ms": 10_000,
        "context_pack": {
            "practice_items": [
                {"item_version_id": 11},
                {"item_version_id": 12},
            ]
        },
        "last_verdict": {
            "verdict": Verdict.CORRECT,
            "level": 0.8,
            "evidence_n": 2,
        },
    }
    state.update(overrides)
    return state


class DecideTest(unittest.TestCase):
    def test_time_up_goes_to_summary(self) -> None:
        cmd = decide(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(),
            ctx=make_ctx(),
            now_ms=10_000,
        )
        self.assertEqual(cmd.goto, "summary")

    def test_explanation_only_passes(self) -> None:
        cmd = decide(
            make_state(assessment_mode=1),  # type: ignore[arg-type]
            repos=make_repos(),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "finish_kp")
        self.assertEqual(cmd.update["kp_outcome"], KPStatus.PASSED)

    def test_mastered_goes_to_finish_passed(self) -> None:
        cmd = decide(
            make_state(),  # type: ignore[arg-type]
            repos=make_repos(),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "finish_kp")
        self.assertEqual(cmd.update["kp_outcome"], KPStatus.PASSED)

    def test_correct_but_not_mastered_goes_to_remaining_practice(self) -> None:
        cmd = decide(
            make_state(
                last_verdict={"verdict": Verdict.CORRECT, "level": 0.5, "evidence_n": 1}
            ),  # type: ignore[arg-type]
            repos=make_repos(rows=[{"item_version_id": 11, "source": 0}]),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "practice")
        self.assertIsNone(cmd.update["current_item_version_id"])
        self.assertEqual(cmd.update["answer_attempt"], 1)

    def test_wrong_with_no_remaining_replans(self) -> None:
        cmd = decide(
            make_state(
                last_verdict={"verdict": Verdict.INCORRECT, "level": 0.0, "evidence_n": 1}
            ),  # type: ignore[arg-type]
            repos=make_repos(
                rows=[
                    {"item_version_id": 11, "source": 0},
                    {"item_version_id": 12, "source": 0},
                ]
            ),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "prepare")
        self.assertEqual(cmd.update["strategy"], 1)
        self.assertEqual(cmd.update["cycle"], 1)

    def test_strategy_mapping_1_to_4(self) -> None:
        cmd = decide(
            make_state(
                strategy=1,
                cycle=1,
                last_verdict={"verdict": Verdict.INCORRECT, "level": 0.0, "evidence_n": 1},
            ),  # type: ignore[arg-type]
            repos=make_repos(
                rows=[
                    {"item_version_id": 11, "source": 0},
                    {"item_version_id": 12, "source": 0},
                ]
            ),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "prepare")
        self.assertEqual(cmd.update["strategy"], 4)
        self.assertEqual(cmd.update["cycle"], 2)

    def test_no_remaining_and_max_cycle_abandons(self) -> None:
        cmd = decide(
            make_state(
                strategy=4,
                cycle=2,
                last_verdict={"verdict": Verdict.INCORRECT, "level": 0.0, "evidence_n": 1},
            ),  # type: ignore[arg-type]
            repos=make_repos(
                rows=[
                    {"item_version_id": 11, "source": 0},
                    {"item_version_id": 12, "source": 0},
                ]
            ),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "finish_kp")
        self.assertEqual(cmd.update["kp_outcome"], KPStatus.ABANDONED)

    def test_needs_judge_with_remaining_goes_next(self) -> None:
        cmd = decide(
            make_state(
                last_verdict={"verdict": Verdict.NEEDS_JUDGE, "level": 0.0, "evidence_n": 0}
            ),  # type: ignore[arg-type]
            repos=make_repos(rows=[{"item_version_id": 11, "source": 0}]),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "practice")

    def test_needs_judge_no_remaining_goes_summary_without_abandon(self) -> None:
        cmd = decide(
            make_state(
                last_verdict={"verdict": Verdict.NEEDS_JUDGE, "level": 0.0, "evidence_n": 0}
            ),  # type: ignore[arg-type]
            repos=make_repos(
                rows=[
                    {"item_version_id": 11, "source": 0},
                    {"item_version_id": 12, "source": 0},
                ]
            ),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "summary")

    def test_last_question_pending_stays_current_not_abandoned_or_relearned(self) -> None:
        cmd = decide(
            make_state(
                last_verdict={"verdict": Verdict.NEEDS_JUDGE, "level": 0.0, "evidence_n": 0}
            ),  # type: ignore[arg-type]
            repos=make_repos(
                rows=[
                    {"item_version_id": 11, "source": 0, "verdict": Verdict.CORRECT},
                    {"item_version_id": 12, "source": 0, "verdict": Verdict.NEEDS_JUDGE},
                ]
            ),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "summary")
        self.assertNotIn("kp_outcome", cmd.update or {})
        self.assertNotIn("cycle", cmd.update or {})
        self.assertNotIn("strategy", cmd.update or {})

    def test_pending_after_failed_retry_success_does_not_force_relearn(self) -> None:
        # 首答 pending，retry（attempt=2）答对但不计 evidence；仍有待判首答，
        # 不能因证据暂不足而 cycle+1 重讲。
        cmd = decide(
            make_state(
                last_verdict={"verdict": Verdict.CORRECT, "level": 2 / 3, "evidence_n": 1}
            ),  # type: ignore[arg-type]
            repos=make_repos(
                rows=[
                    {"item_version_id": 11, "source": 0, "attempt_no": 1,
                     "verdict": Verdict.CORRECT},
                    {"item_version_id": 12, "source": 0, "attempt_no": 1,
                     "verdict": Verdict.NEEDS_JUDGE},
                    {"item_version_id": 12, "source": 0, "attempt_no": 2,
                     "verdict": Verdict.CORRECT},
                ]
            ),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "summary")
        self.assertNotIn("kp_outcome", cmd.update or {})
        self.assertNotIn("cycle", cmd.update or {})

    def test_pending_prevents_abandon_when_cycle_exhausted(self) -> None:
        cmd = decide(
            make_state(
                strategy=4,
                cycle=2,
                last_verdict={"verdict": Verdict.INCORRECT, "level": 0.0, "evidence_n": 1},
            ),  # type: ignore[arg-type]
            repos=make_repos(
                rows=[
                    {"item_version_id": 11, "source": 0, "verdict": Verdict.NEEDS_JUDGE},
                    {"item_version_id": 12, "source": 0, "verdict": Verdict.INCORRECT},
                ]
            ),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "summary")
        self.assertNotIn("kp_outcome", cmd.update or {})

    def test_pending_does_not_block_confirmed_mastery(self) -> None:
        cmd = decide(
            make_state(
                last_verdict={"verdict": Verdict.CORRECT, "level": 0.8, "evidence_n": 2}
            ),  # type: ignore[arg-type]
            repos=make_repos(
                rows=[
                    {"item_version_id": 11, "source": 0, "verdict": Verdict.CORRECT},
                    {"item_version_id": 12, "source": 0, "verdict": Verdict.NEEDS_JUDGE},
                ]
            ),
            ctx=make_ctx(),
            now_ms=1_000,
        )
        self.assertEqual(cmd.goto, "finish_kp")
        self.assertEqual(cmd.update["kp_outcome"], KPStatus.PASSED)


if __name__ == "__main__":
    unittest.main()
