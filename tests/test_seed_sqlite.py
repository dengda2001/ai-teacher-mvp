"""ch23 seed + SQLite repository adapter 集成测试（临时 DB，不依赖 LLM）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from app.seed import seed_ch23
from domain.enums import ChapterStatus, ItemPurpose, KPStatus
from infra.sqlite import open_store
from runtime.teaching.contracts import RunContext
from runtime.teaching.nodes import prepare


class SeedAndSqliteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "ch23.sqlite"
        self.counts = seed_ch23(self.db)
        self.store = open_store(self.db)
        self.repos = self.store.repos

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_seed_counts_and_idempotent(self) -> None:
        self.assertEqual(self.counts["knowledge_point"], 10)
        self.assertEqual(self.counts["lesson_block"], 59)
        self.assertEqual(self.counts["equation"], 7)
        self.assertEqual(self.counts["visual"], 4)
        self.assertEqual(self.counts["item"], 22)
        self.assertEqual(self.counts["item_version"], 22)
        counts_again = seed_ch23(self.db)
        self.assertEqual(counts_again, self.counts)

    def test_thresholds_and_explanation_only(self) -> None:
        rows = self.store.conn.execute(
            "SELECT anchor, assessment_mode, min_evidence, threshold "
            "FROM knowledge_point ORDER BY ordinal"
        ).fetchall()
        modes = {row["anchor"]: (row["assessment_mode"], row["min_evidence"], row["threshold"]) for row in rows}
        for anchor in ("heat", "filament", "home", "earth", "fuse", "energy", "water"):
            self.assertEqual(modes[anchor][0], 0, anchor)
            self.assertEqual(modes[anchor][1], 2, anchor)
            self.assertAlmostEqual(modes[anchor][2], 0.75, msg=anchor)
        self.assertEqual(modes["grid"][0], 1)
        self.assertEqual(modes["rcd"][0], 1)
        self.assertEqual(modes["rcd"][1], 0)
        self.assertEqual(modes["formula-sheet"][0], 1)

    def test_answer_specs_are_grader_compatible(self) -> None:
        rows = self.store.conn.execute(
            "SELECT i.purpose, iv.answer_type, iv.gradeable, iv.answer_spec, iv.answer "
            "FROM item i JOIN item_version iv ON iv.item_id=i.id "
            "WHERE i.purpose=1 ORDER BY i.id"
        ).fetchall()
        self.assertEqual(len(rows), 14)
        for row in rows:
            self.assertIn(row["answer_type"], (0, 3))
            self.assertIn(row["gradeable"], (0, 1, 2))
            self.assertTrue(str(row["answer"] or "").strip())
            spec = json.loads(row["answer_spec"])
            self.assertIn(spec["type"], ("numeric", "short_text"))
            if spec["type"] == "numeric":
                fields = spec.get("fields") or []
                self.assertTrue(fields)
                for field in fields:
                    self.assertTrue(field.get("key"))
                    self.assertIsInstance(field.get("value"), (int, float))
                    self.assertGreaterEqual(float(field.get("tolerance", 0)), 0)

    def test_content_blocks_equations_visuals(self) -> None:
        blocks = self.repos.content.blocks(1)
        self.assertEqual([block["kind"] for block in blocks], [0, 1, 2, 4, 6, 7, 3])
        payload = json.loads(blocks[3]["payload"])
        self.assertFalse(payload["ordered"])
        self.assertEqual(len(payload["items"]), 7)
        self.assertEqual(len(self.repos.content.equations(1)), 1)
        self.assertEqual(len(self.repos.content.equations(8)), 1)
        self.assertEqual(len(self.repos.content.equations(9)), 1)
        self.assertEqual(len(self.repos.content.equations(10)), 4)
        visuals = self.repos.content.visuals(2)
        self.assertEqual(len(visuals), 4)
        self.assertEqual(visuals[3]["kind"], 1)
        self.assertTrue(visuals[0]["description"].startswith("Figure 23.1"))

    def test_prepare_context_does_not_leak_answers(self) -> None:
        ctx = RunContext(
            trace_id="trace-test",
            thread_id="2:1:1",
            lesson_session_id=1,
            kp_id=None,
            step="prepare",
            purpose="prepare",
        )
        out = prepare(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1},
            repos=self.repos,
            ctx=ctx,
        )
        self.assertEqual(out["kp_id"], 1)
        self.assertEqual(out["threshold"], 0.75)
        self.assertEqual(len(out["context_pack"]["examples"]), 1)
        self.assertEqual(len(out["context_pack"]["practice_items"]), 2)
        for item in out["context_pack"]["examples"] + out["context_pack"]["practice_items"]:
            self.assertNotIn("answer", item)
            self.assertNotIn("answer_spec", item)
            self.assertNotIn("solution_steps", item)
            self.assertNotIn("provenance", item)

    def test_progress_seed_and_mark(self) -> None:
        self.repos.progress.seed_for_chapter(2, 1)
        rows = self.repos.progress.list_for_chapter(2, 1)
        self.assertEqual(len(rows), 9)  # formula-sheet 不进入教学进度
        self.assertTrue(all(row["status"] == KPStatus.PENDING for row in rows))
        self.repos.progress.mark(2, 1, KPStatus.CURRENT)
        self.repos.progress.mark(2, 2, KPStatus.CURRENT)
        rows = self.repos.progress.list_for_chapter(2, 1)
        self.assertEqual(next(row for row in rows if row["kp_id"] == 1)["status"], KPStatus.PENDING)
        self.assertEqual(next(row for row in rows if row["kp_id"] == 2)["status"], KPStatus.CURRENT)

    def test_answer_idempotency_and_duplicate_submission(self) -> None:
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
        kwargs = dict(
            submission_id="sub-1",
            tenant_id=1,
            student_id=2,
            lesson_session_id=session_id,
            item_version_id=9,
            cycle=0,
            attempt_no=1,
            strategy=0,
            submitted='{"R":"4.0","P":"36","W":"8640"}',
            verdict=1,
            score=1.0,
            source=0,
            time_s=1.0,
            trace_id="trace",
            created_at=2_000_000,
        )
        first = self.repos.answers.insert(**kwargs)
        second = self.repos.answers.insert(**kwargs)
        self.assertEqual(first, second)
        count = self.store.conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0]
        self.assertEqual(count, 1)
        self.assertEqual(len(self.repos.answers.first_attempts(2, 1, 0)), 1)

    def test_stale_session_expired(self) -> None:
        self.repos.sessions.create(
            tenant_id=1,
            student_id=2,
            product_id=1,
            chapter_id=1,
            time_budget_s=2400,
            credits_charged=1,
            started_at=1_000_000,
            ends_at=3_400_000,
        )
        self.assertEqual(self.repos.sessions.expire_stale(10_000_000), 1)
        self.assertIsNone(self.repos.sessions.get_active(2, 1))

    def test_memory_upsert_and_load_pack(self) -> None:
        self.repos.memory.upsert(
            tenant_id=1,
            student_id=2,
            kind=3,
            memory_key="lesson_summary:1",
            content="summary",
            structured='{"weak_kp_ids":[1]}',
            confidence=1.0,
            evidence_count=1,
            source=0,
            status=1,
            chapter_id=1,
            last_seen_at=100,
        )
        self.repos.memory.upsert(
            tenant_id=1,
            student_id=2,
            kind=3,
            memory_key="lesson_summary:1",
            content="summary",
            structured='{"weak_kp_ids":[1]}',
            confidence=1.0,
            evidence_count=1,
            source=0,
            status=1,
            chapter_id=1,
            last_seen_at=100,
        )
        rows = self.repos.memory.load_pack(2, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["content"], "summary")
        self.assertEqual(rows[0]["evidence_count"], 1)


    def test_prepare_marks_first_pending_current_and_view_in_progress(self) -> None:
        ctx = RunContext(
            trace_id="trace-test",
            thread_id="2:1:1",
            lesson_session_id=1,
            kp_id=None,
            step="prepare",
            purpose="prepare",
        )
        out = prepare(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1},
            repos=self.repos,
            ctx=ctx,
        )
        self.assertEqual(out["kp_id"], 1)
        rows = self.repos.progress.list_for_chapter(2, 1)
        current_rows = [row for row in rows if row["status"] == KPStatus.CURRENT]
        self.assertEqual(len(current_rows), 1)
        self.assertEqual(current_rows[0]["kp_id"], 1)
        self.assertEqual(
            next(row for row in rows if row["kp_id"] == 1)["state_version"], 1
        )
        view = self.repos.progress.chapter_progress(2, 1)
        self.assertEqual(view["status"], ChapterStatus.IN_PROGRESS)

        # 再次 prepare：已 current 不重复写，state_version 不变。
        prepare(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1, "kp_id": 1},
            repos=self.repos,
            ctx=ctx,
        )
        row = self.repos.progress.get(2, 1)
        self.assertEqual(row["status"], KPStatus.CURRENT)
        self.assertEqual(row["state_version"], 1)


if __name__ == "__main__":
    unittest.main()
