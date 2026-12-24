"""离线全章集成测试：真实 SQLite + 真实教学图 + Fake LLM，跑完 9 个教学 KP。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from api.view import SnapshotBuilder, kp_ext
from app.seed import seed_ch23
from domain.enums import (
    AnswerSource,
    EventName,
    KPStatus,
    LessonEndReason,
    LessonStatus,
    MemoryKind,
    Verdict,
)
from infra.sqlite import open_store
from runtime.teaching.contracts import Explanation, GradeResult, RunContext
from runtime.teaching.graph import GraphDeps, build_graph


class FakeTeacher:
    def explain(self, kp, material, state, strategy):
        return Explanation(text="explain")

    def explain_stream(self, kp, material, state, strategy, on_chunk):
        text = "explain"
        on_chunk(text)
        return Explanation(text=text)

    def feedback(self, item, submitted, result, *, trace_id=None):
        return "feedback"

    def answer(self, question, kp, material, state):
        return "answer"

    def answer_stream(self, question, kp, material, state, on_chunk):
        on_chunk("answer")
        return "answer"


class FakePlanner:
    def plan_segments(self, kp, material, state, strategy):
        blocks = material.get("blocks") or []
        groups = [blocks[i : i + 3] for i in range(0, len(blocks), 3)]
        return [
            {
                "segment_id": f"seg:{index}",
                "title": f"segment {index}",
                "block_ids": [int(block["id"]) for block in group],
                "goal": "cover blocks",
            }
            for index, group in enumerate(groups[:4])
        ]


class FakeGrader:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def __call__(self, item, submitted):
        self.calls.append(int(item["item_version_id"]))
        return GradeResult(
            verdict=int(Verdict.CORRECT),
            score=1.0,
            detail="全部正确",
        )


class FullChapterSqliteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "ch23.sqlite"
        seed_ch23(self.db)
        self.store = open_store(self.db)
        self.repos = self.store.repos

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_full_chapter_flow_with_sqlite(self) -> None:
        session_id = self.repos.sessions.create(
            tenant_id=1,
            student_id=2,
            product_id=1,
            chapter_id=1,
            time_budget_s=2400,
            credits_charged=1,
            started_at=1_000_000,
            ends_at=3_400_000,
        )
        ctx = RunContext(
            trace_id="trace-full-chapter",
            thread_id=f"2:1:{session_id}",
            lesson_session_id=session_id,
            kp_id=None,
            step="graph",
            purpose="full_chapter_test",
        )
        grader = FakeGrader()
        graph = build_graph(
            GraphDeps(
                repos=self.repos,
                ctx=ctx,
                teacher=FakeTeacher(),  # type: ignore[arg-type]
                grader=grader,
                planner=FakePlanner(),  # type: ignore[arg-type]
                now_fn=lambda: 1_000_000,
                checkpointer=InMemorySaver(),
            )
        )
        config = {"configurable": {"thread_id": ctx.thread_id}}
        out = graph.invoke(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1},
            config=config,
        )

        steps = 0
        while out.get("__interrupt__"):
            steps += 1
            self.assertLess(steps, 300, "全章流程中断次数异常")
            interrupt = out["__interrupt__"][0]
            payload = getattr(interrupt, "value", None)
            kind = payload.get("type") if isinstance(payload, dict) else None
            if kind == "student_turn":
                event = {"type": "continue"}
            elif kind == "example_question":
                event = {"type": "skip"}
            elif kind == "practice_question":
                if int(payload.get("answer_type", 3)) == 0:
                    fields = payload.get("fields") or []
                    answer = {str(field.get("key")): "0" for field in fields}
                    event = {"type": "submit", "answer": answer}
                else:
                    event = {"type": "submit", "answer": "fake answer"}
            else:
                event = {"type": "continue"}
            out = graph.invoke(Command(resume=event), config=config)

        # 章节结束与状态
        self.assertTrue(out.get("chapter_complete"))
        self.assertIsNone(out.get("kp_id"))
        view = self.repos.progress.chapter_progress(2, 1)
        self.assertEqual(view["status"], 2)
        self.assertEqual(view["kps_required"], 9)
        self.assertEqual(view["kps_passed"], 9)
        self.assertAlmostEqual(view["coverage"], 1.0)

        rows = self.repos.progress.list_for_chapter(2, 1)
        self.assertEqual(len(rows), 9)
        self.assertTrue(all(row["status"] == KPStatus.PASSED for row in rows))
        # heat 有 2 道自动通过练习；filament/home/earth/fuse 各 1 道。
        self.assertEqual(next(r for r in rows if r["kp_id"] == 1)["evidence_n"], 2)
        for kp_id in (2, 4, 5, 6):
            self.assertEqual(next(r for r in rows if r["kp_id"] == kp_id)["evidence_n"], 1, kp_id)
        # 待审例外（Q12/Q14/Q16/Q19-Q22）与 explanation_only 的 grid/rcd 无 practice。
        for kp_id in (3, 7, 8, 9):
            self.assertEqual(next(r for r in rows if r["kp_id"] == kp_id)["evidence_n"], 0, kp_id)
        self.assertEqual(len(grader.calls), 6)
        answers = self.store.conn.execute("SELECT * FROM answer ORDER BY id").fetchall()
        self.assertEqual(len(answers), 6)
        self.assertTrue(all(row["source"] == int(AnswerSource.PRACTICE) for row in answers))
        self.assertTrue(all(row["attempt_no"] == 1 for row in answers))
        self.assertTrue(all(row["verdict"] == int(Verdict.CORRECT) for row in answers))

        evidence = self.store.bff.correct_evidence(2, 1)
        self.assertEqual(sum(k.get("independent", 0) for k in evidence.values()), 6)

        self.assertTrue({3, 7, 8, 9}.isdisjoint(evidence))
        # Simulate incomplete historical events and repeated sessions in this temporary DB.
        conn = self.store.conn
        conn.execute("SAVEPOINT historical_evidence")
        try:
            for answer, props in zip(answers, [
                '{"support":"independent"}', '[]', '{"hint_level":1,"support":"independent"}',
                '{"hint_level":0,"support":"question"}',
            ]):
                conn.execute("UPDATE event SET props=? WHERE client_event_id=?", (props, answer["submission_id"]))
            conn.execute("UPDATE answer SET cycle=1 WHERE id=?", (answers[4]["id"],))
            conn.execute("UPDATE answer SET attempt_no=2 WHERE id=?", (answers[5]["id"],))
            counts = self.store.bff.correct_evidence(2, 1)
            self.assertEqual(counts, self.store.bff.correct_evidence(2, 1, lesson_id=session_id))
            self.assertEqual(self.store.bff.correct_evidence(2, 1, lesson_id=session_id + 1), {})
            totals = {}
            for categories in counts.values():
                for kind, count in categories.items():
                    totals[kind] = totals.get(kind, 0) + count
            self.assertEqual(totals, {"unknown": 2, "hint": 1, "question": 1, "repeat": 2})
        finally:
            conn.execute("ROLLBACK TO historical_evidence")
            conn.execute("RELEASE historical_evidence")

        # 课次与总结/事件
        session = self.repos.sessions.get(session_id)
        self.assertEqual(session["status"], int(LessonStatus.ENDED))
        self.assertEqual(session["ended_reason"], int(LessonEndReason.COMPLETED))
        memories = self.repos.memory.list(2, kind=int(MemoryKind.LESSON_SUMMARY))
        self.assertEqual(len(memories), 1)
        prompt, entry = SnapshotBuilder(self.store, session, 3_400_000).build_summary({}, None, [])
        self.assertEqual(prompt["lesson_evidence"], {kp_ext(k): v for k, v in evidence.items()})
        self.assertEqual(prompt["unavailable_kp_ids"], [kp_ext(8), kp_ext(9)])
        self.assertEqual(entry["unavailable_kp_ids"], prompt["unavailable_kp_ids"])
        for private in ("answer_spec", "review_note", "item_version_id", "pending_review"):
            self.assertNotIn(private, json.dumps(prompt))
        summary = json.loads(memories[0]["structured"])
        self.assertEqual(summary["chapter_progress"], {"mastered": 5, "total": 5})
        self.assertEqual(summary["explained_kp_ids"], [3, 7, 8, 9])
        self.assertTrue({3, 7, 8, 9}.isdisjoint(summary["mastered_kp_ids"] + summary["unverified_kp_ids"]))
        events = self.store.conn.execute(
            "SELECT name FROM event WHERE lesson_session_id=? ORDER BY id", (session_id,)
        ).fetchall()
        names = [row["name"] for row in events]
        self.assertEqual(names.count(int(EventName.ANSWER_SUBMITTED)), 6)
        self.assertEqual(names.count(int(EventName.LESSON_COMPLETED)), 1)
        self.assertEqual(names[-1], int(EventName.LESSON_COMPLETED))


if __name__ == "__main__":
    unittest.main()
