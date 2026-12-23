"""grade 节点测试：判分、answer 写入、kp_progress 投影、待判保存。"""
from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path
from typing import Any

from app.seed import ensure_schema
from domain.enums import AnswerSource, Verdict
from domain.repositories import Repos
from infra.sqlite.repos import SqliteAnswerRepo, SqliteStepRepo
from runtime.teaching.contracts import GradeResult, RunContext
from runtime.teaching.nodes import _submission_id, grade


class FakeItemRepo:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def by_version_id(self, item_version_id: int) -> dict[str, Any] | None:
        self.calls.append(item_version_id)
        return {
            "item_version_id": item_version_id,
            "item_id": 7,
            "stem": "What is P?",
            "answer_type": 0,
        }


class FakeAnswerRepo:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    def insert(self, **fields: Any) -> int:
        # 模拟 UNIQUE(submission_id)：重复插入直接忽略
        if any(row["submission_id"] == fields["submission_id"] for row in self.rows):
            return 0
        self.rows.append(fields)
        return len(self.rows)

    def get_by_submission_id(self, submission_id: str) -> dict[str, Any] | None:
        for row in self.rows:
            if row.get("submission_id") == submission_id:
                return row
        return None

    def list_pending(
        self,
        student_id: int,
        *,
        kp_id: int | None = None,
        lesson_session_id: int | None = None,
        cycle: int | None = None,
        source: int | None = None,
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for row in self.rows:
            verdict = row.get("verdict")
            if verdict is None or int(verdict) not in (
                int(Verdict.NEEDS_JUDGE),
                int(Verdict.ERROR),
            ):
                continue
            if source is not None and row.get("source") != source:
                continue
            if cycle is not None and row.get("cycle") != cycle:
                continue
            result.append(row)
        return result

    def list_for_kp(self, student_id: int, kp_id: int) -> list[dict[str, Any]]:
        return self.rows

    def first_attempts(
        self, student_id: int, kp_id: int, cycle: int
    ) -> list[dict[str, Any]]:
        return [
            row
            for row in self.rows
            if row["attempt_no"] == 1 and row["cycle"] == cycle
        ]


class FakeProgressRepo:
    def __init__(self) -> None:
        self.upserts: list[dict[str, Any]] = []

    def upsert(self, student_id: int, kp_id: int, **fields: Any) -> None:
        self.upserts.append({"student_id": student_id, "kp_id": kp_id, **fields})


def make_repos(
    items: FakeItemRepo, answers: FakeAnswerRepo, progress: FakeProgressRepo
) -> Repos:
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=progress,
        items=items,
        content=None,
        answers=answers,
        memory=None,
        events=None,
    )


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-1",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="grade",
        purpose="grade",
    )


def make_state(**overrides: Any) -> dict[str, Any]:
    state = {
        "tenant_id": 1,
        "student_id": 2,
        "lesson_session_id": 10,
        "kp_id": 1,
        "current_item_version_id": 11,
        "cycle": 0,
        "answer_attempt": 1,
        "strategy": 0,
        "submission": {"answer": {"P": "36"}, "think_s": 12.5},
    }
    state.update(overrides)
    return state


class GradeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.items = FakeItemRepo()
        self.answers = FakeAnswerRepo()
        self.progress = FakeProgressRepo()
        self.repos = make_repos(self.items, self.answers, self.progress)

    def test_retired_item_in_resumed_checkpoint_has_no_new_evidence(self) -> None:
        self.items.by_version_id = lambda item_id: {"item_version_id": item_id, "item_status": 1}
        calls = []
        out = grade(make_state(), repos=self.repos, ctx=make_ctx(),
                    grader=lambda *args, **kwargs: calls.append(args), event={}, now_ms=1000)
        self.assertEqual(calls, [])
        self.assertEqual(out["last_verdict"]["verdict"], Verdict.NEEDS_JUDGE)
        self.assertEqual(self.progress.upserts[-1]["evidence_n"], 0)

    def test_correct_first_attempt_updates_projection(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.CORRECT, score=1.0, detail="OK")

        out = grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={"type": "submit"},
            now_ms=1000,
        )

        self.assertEqual(len(self.answers.rows), 1)
        row = self.answers.rows[0]
        self.assertEqual(row["source"], AnswerSource.PRACTICE)
        self.assertEqual(row["verdict"], Verdict.CORRECT)
        self.assertEqual(row["attempt_no"], 1)
        self.assertEqual(
            self.progress.upserts[-1]["correct_n"], 1
        )
        self.assertEqual(self.progress.upserts[-1]["wrong_n"], 0)
        self.assertEqual(self.progress.upserts[-1]["evidence_n"], 1)
        self.assertGreater(self.progress.upserts[-1]["level"], 0.6)
        self.assertEqual(out["last_verdict"]["verdict"], Verdict.CORRECT)
        self.assertEqual(out["last_node"], "grade")
        self.assertIsNone(out["submission"])

    def test_support_is_separate_from_grading(self) -> None:
        for state, expected in [
            ({}, "independent"),
            ({"asked_item_id": 11}, "question"),
            ({"hint_level": 1, "asked_item_id": 11}, "hint"),
            ({"answer_attempt": 2, "hint_level": 1}, "repeat"),
            ({"cycle": 1}, "repeat"),
        ]:
            with self.subTest(state=state):
                self.answers.rows.clear()
                out = grade(
                    make_state(**state), repos=self.repos, ctx=make_ctx(),
                    grader=lambda *_: GradeResult(verdict=Verdict.CORRECT, score=1.0),
                    event={"type": "submit"}, now_ms=1000,
                )
                self.assertEqual(out["last_verdict"]["support"], expected)
                self.assertEqual(self.answers.rows[0]["verdict"], Verdict.CORRECT)

    def test_prior_review_prevents_first_independent_label(self) -> None:
        self.answers.insert(
            submission_id="review", item_version_id=11, source=AnswerSource.DIAGNOSTIC,
            attempt_no=1, cycle=2,
        )
        out = grade(
            make_state(), repos=self.repos, ctx=make_ctx(),
            grader=lambda *_: GradeResult(verdict=Verdict.CORRECT, score=1.0),
            event={"type": "submit"}, now_ms=1000,
        )
        self.assertEqual(out["last_verdict"]["support"], "repeat")

    def test_partial_counts_as_wrong(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.PARTIAL, score=0.5)

        grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )
        self.assertEqual(self.progress.upserts[-1]["wrong_n"], 1)
        self.assertEqual(self.progress.upserts[-1]["evidence_n"], 1)

    def test_needs_judge_does_not_count_evidence(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.NEEDS_JUDGE, score=None)

        grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )
        self.assertEqual(self.progress.upserts[-1]["evidence_n"], 0)
        self.assertEqual(self.progress.upserts[-1]["level"], 0.0)

    def test_grader_exception_becomes_needs_judge(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            raise RuntimeError("judge timeout")

        out = grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )
        self.assertEqual(out["last_verdict"]["verdict"], Verdict.NEEDS_JUDGE)
        self.assertEqual(self.answers.rows[0]["verdict"], Verdict.NEEDS_JUDGE)

    def test_duplicate_submission_is_idempotent(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            return GradeResult(verdict=Verdict.CORRECT, score=1.0)

        kwargs = dict(
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )
        grade(make_state(), **kwargs)  # type: ignore[arg-type]
        grade(make_state(), **kwargs)  # type: ignore[arg-type]
        self.assertEqual(len(self.answers.rows), 1)
        self.assertEqual(self.progress.upserts[-1]["correct_n"], 1)

    def test_answer_is_serialized_as_json(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            self.assertEqual(submitted, '{"P": "36"}')
            return GradeResult(verdict=Verdict.CORRECT, score=1.0)

        grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )

    def test_last_question_timeout_saves_pending_answer_with_stable_key(self) -> None:
        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            raise TimeoutError("judge timeout")

        out = grade(
            make_state(),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )

        expected_key = _submission_id("2:1:10", 11, 0, 1, int(AnswerSource.PRACTICE))
        self.assertEqual(len(self.answers.rows), 1)
        row = self.answers.rows[0]
        self.assertEqual(row["submission_id"], expected_key)
        self.assertEqual(row["submitted"], '{"P": "36"}')
        self.assertEqual(row["verdict"], Verdict.NEEDS_JUDGE)
        self.assertEqual(row["source"], AnswerSource.PRACTICE)
        self.assertEqual(row["attempt_no"], 1)
        self.assertEqual(row["cycle"], 0)
        self.assertEqual(out["last_verdict"]["verdict"], Verdict.NEEDS_JUDGE)
        self.assertEqual(out["last_verdict"]["submission_id"], expected_key)
        self.assertEqual(out["last_submission"], {"answer": {"P": "36"}, "think_s": 12.5})
        self.assertEqual(self.progress.upserts[-1]["wrong_n"], 0)
        self.assertEqual(self.progress.upserts[-1]["evidence_n"], 0)
        self.assertAlmostEqual(self.progress.upserts[-1]["level"], 0.0)

        # 待判记录可按 submission_id 与待判筛选找回，原提交不丢。
        pending = self.answers.get_by_submission_id(expected_key)
        self.assertIsNotNone(pending)
        self.assertEqual(pending["submitted"], '{"P": "36"}')
        listed = self.answers.list_pending(2, cycle=0, source=AnswerSource.PRACTICE)
        self.assertEqual([r["submission_id"] for r in listed], [expected_key])

    def test_duplicate_pending_save_is_idempotent_without_regrading(self) -> None:
        calls: list[str] = []

        def grader(item: dict[str, Any], submitted: str) -> GradeResult:
            calls.append(submitted)
            raise TimeoutError("judge timeout")

        kwargs = dict(
            repos=self.repos,
            ctx=make_ctx(),
            grader=grader,
            event={},
            now_ms=1000,
        )
        first = grade(make_state(), **kwargs)  # type: ignore[arg-type]
        second = grade(make_state(), **kwargs)  # type: ignore[arg-type]

        # 首次 grade 内重试 1 次（2 次调用）；重复请求复用已存待判记录，不再调 grader。
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(self.answers.rows), 1)
        self.assertEqual(len(self.answers.list_pending(2, cycle=0)), 1)
        self.assertEqual(len(self.progress.upserts), 1)
        for out in (first, second):
            self.assertEqual(out["last_verdict"]["verdict"], Verdict.NEEDS_JUDGE)
            self.assertEqual(
                out["last_verdict"]["submission_id"],
                self.answers.rows[0]["submission_id"],
            )

        # 首次成功后再重复提交同样幂等复用，不新增证据行。
        ok_calls: list[str] = []

        def ok_grader(item: dict[str, Any], submitted: str) -> GradeResult:
            ok_calls.append(submitted)
            return GradeResult(verdict=Verdict.CORRECT, score=1.0)

        grade(
            make_state(cycle=1),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=ok_grader,
            event={},
            now_ms=1000,
        )
        grade(
            make_state(cycle=1),  # type: ignore[arg-type]
            repos=self.repos,
            ctx=make_ctx(),
            grader=ok_grader,
            event={},
            now_ms=1000,
        )
        self.assertEqual(len(ok_calls), 1)
        self.assertEqual(len(self.answers.rows), 2)


class PendingGradeRepoTest(unittest.TestCase):
    """真实 SQLite repository：待判记录幂等、可找回、首次写入为准。"""

    SCHEMA = Path(__file__).resolve().parents[1] / "db" / "schema.sql"

    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(self.SCHEMA.read_text(encoding="utf-8"))
        self.conn.executescript(
            """
            INSERT INTO tenant(id,code,name,status,created_at,updated_at)
              VALUES(1,'demo','Demo School',0,0,0);
            INSERT INTO app_user(id,tenant_id,email,display_name,role,status,created_at,updated_at)
              VALUES(2,1,'student@example.com','Student',0,0,0,0);
            INSERT INTO subject(id,code,name,status,created_at,updated_at)
              VALUES(1,'physics','Physics',0,0,0);
            INSERT INTO chapter(id,subject_id,code,title,rel_path,ordinal,status,created_at,updated_at)
              VALUES(1,1,'ch23','Heating','ch23.html',23,1,0,0);
            INSERT INTO knowledge_point(id,chapter_id,code,anchor,title,ordinal,is_teachable,is_required,threshold,min_evidence,assessment_mode,created_at,updated_at)
              VALUES(1,1,'ch23#heat','heat','Heat',1,1,1,0.8,2,0,0,0);
            INSERT INTO item(id,code,knowledge_point_id,purpose,difficulty,skill_tags,misconception,status,created_at,updated_at)
              VALUES(1,'q1',1,1,3,'[]',NULL,0,0,0);
            INSERT INTO item_version(id,item_id,version,stem,answer_type,gradeable,answer,answer_spec,status,is_current,created_at)
              VALUES(11,1,1,'What is P?',3,1,'460','{}',4,1,0);
            INSERT INTO lesson_product(id,code,kind,duration_s,max_chapters,credit_cost,price_cents,currency,status,created_at,updated_at)
              VALUES(1,'single_40min',1,2400,1,1,499,'EUR',0,0,0);
            INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,started_at,ends_at,time_budget_s,remaining_s,credits_charged,created_at,updated_at)
              VALUES(1,1,2,1,1,1,0,2400,2400,2400,1,0,0);
            """
        )
        self.conn.commit()
        self.repo = SqliteAnswerRepo(self.conn)
        self.steps = SqliteStepRepo(self.conn)

    def tearDown(self) -> None:
        self.conn.close()

    def _answer(self, verdict: int, submitted: str = "50 A") -> dict[str, Any]:
        return {
            "submission_id": "pending-sub-1",
            "tenant_id": 1,
            "student_id": 2,
            "lesson_session_id": 1,
            "item_version_id": 11,
            "cycle": 0,
            "attempt_no": 1,
            "strategy": 0,
            "submitted": submitted,
            "verdict": verdict,
            "score": None,
            "source": int(AnswerSource.PRACTICE),
            "time_s": 1.0,
            "trace_id": "trace-1",
            "created_at": 1000,
        }

    def test_upgrade_v2_adds_regrade_table_without_rebuilding_answers(self) -> None:
        self.steps.commit_practice_answer(answer=self._answer(Verdict.ERROR), kp_id=1)
        self.conn.execute("DROP TABLE answer_regrade")
        self.assertFalse(ensure_schema(self.conn))
        self.assertFalse(ensure_schema(self.conn))
        row = self.repo.lesson_regrades(2, 1)[0]
        self.assertEqual(row["submitted"], "50 A")
        self.assertIsNone(row["started_at"])

    def test_late_regrade_does_not_rewind_a_new_cycle(self) -> None:
        self.steps.commit_practice_answer(answer=self._answer(Verdict.ERROR), kp_id=1)
        row = self.repo.lesson_regrades(2, 1)[0]
        self.conn.execute("UPDATE kp_progress SET cycle=1, strategy=2")
        self.assertTrue(self.steps.claim_regrade(row["submission_id"], 4000))
        self.steps.finish_regrade(row, Verdict.CORRECT, 1.0, "正确", 4002)
        progress = self.conn.execute("SELECT cycle, strategy, evidence_n FROM kp_progress").fetchone()
        self.assertEqual(tuple(progress), (1, 2, 0))
        self.assertEqual(self.repo.get_by_submission_id(row["submission_id"])["verdict"], Verdict.CORRECT)

    def test_regrade_deduplicates_newer_lesson_and_preserves_first_result(self) -> None:
        self.steps.commit_practice_answer(answer=self._answer(Verdict.NEEDS_JUDGE), kp_id=1)
        row = self.repo.lesson_regrades(2, 1)[0]
        self.conn.execute("UPDATE lesson_session SET status=3 WHERE id=1")
        self.conn.execute(
            """INSERT INTO lesson_session(id,tenant_id,student_id,product_id,chapter_id,status,
               started_at,ends_at,time_budget_s,remaining_s,credits_charged,created_at,updated_at)
               VALUES(2,1,2,1,1,1,3000,5400,2400,2400,1,3000,3000)"""
        )
        later = dict(self._answer(Verdict.INCORRECT), submission_id="later", lesson_session_id=2,
                     created_at=3001)
        self.steps.commit_practice_answer(answer=later, kp_id=1)
        self.assertTrue(self.steps.claim_regrade(row["submission_id"], 4000))
        self.assertFalse(self.steps.claim_regrade(row["submission_id"], 4001))
        self.steps.finish_regrade(row, Verdict.CORRECT, 1.0, "正确", 4002)
        self.steps.finish_regrade(row, Verdict.INCORRECT, 0.0, "重复", 4003)
        self.assertFalse(self.steps.claim_regrade(row["submission_id"], 4004))
        counts = self.conn.execute("SELECT correct_n, wrong_n, evidence_n FROM kp_progress").fetchone()
        self.assertEqual(tuple(counts), (1, 0, 1))
        self.assertEqual(self.repo.list_pending(2), [])
        self.assertEqual(self.repo.get_by_submission_id("later")["verdict"], Verdict.INCORRECT)

    def test_pending_record_is_idempotent_and_findable(self) -> None:
        first = self.steps.commit_practice_answer(
            answer=self._answer(int(Verdict.NEEDS_JUDGE)), kp_id=1
        )
        second = self.steps.commit_practice_answer(
            answer=self._answer(int(Verdict.CORRECT)), kp_id=1
        )
        count = self.conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0]
        self.assertEqual(count, 1)
        self.assertTrue(first["new_answer"])
        self.assertFalse(second["new_answer"])
        # 首次写入为准：重复提交不覆盖原判分。
        self.assertEqual(int(second["stored"]["verdict"]), int(Verdict.NEEDS_JUDGE))
        stored = self.repo.get_by_submission_id("pending-sub-1")
        self.assertIsNotNone(stored)
        self.assertEqual(stored["submitted"], "50 A")
        self.assertEqual(int(stored["verdict"]), int(Verdict.NEEDS_JUDGE))
        pending = self.repo.list_pending(
            2, kp_id=1, lesson_session_id=1, cycle=0, source=AnswerSource.PRACTICE
        )
        self.assertEqual(
            [(row["submission_id"], row["submitted"]) for row in pending],
            [("pending-sub-1", "50 A")],
        )
        self.assertEqual(self.repo.list_pending(2, cycle=1), [])


if __name__ == "__main__":
    unittest.main()
