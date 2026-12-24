"""ch23 seed + SQLite repository adapter 集成测试（临时 DB，不依赖 LLM）。"""
from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from app.ch23_source import CHAPTER_CODE, SRC, parse_ch23
from app.course_coverage import coverage_report
from app.import_review import AUTO_APPROVED, PENDING_REVIEW, build_report, write_report
from app.seed import migrate_legacy_review, retire_legacy_drawing, seed_ch23, seed_inventory
from domain.enums import ChapterStatus, EventName, ItemPurpose, KPStatus, Verdict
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

    def test_source_coverage_is_read_only_and_locates_import_gaps(self):
        path = Path(self.tmp.name) / "review.json"
        seed_ch23(self.db, report_path=path)
        report = json.loads(path.read_text())["coverage"]
        inventory = seed_inventory(parse_ch23(), hashlib.sha256(SRC.read_bytes()).hexdigest())
        conn = self.store.conn
        before = conn.total_changes
        self.assertEqual(coverage_report(conn, inventory), report)
        self.assertEqual(conn.total_changes, before)
        self.assertEqual(sum(t["practices"]["available"] for t in report["targets"].values()), 6)
        self.assertTrue({"pending_review", "explanation_only", "available"} <=
                        {t["practice_state"] for t in report["targets"].values()})
        q = next(q for q in inventory["questions"] if len(q["parts"]) > 1)
        inventory["questions"].append(dict(q, code="moved", locator="annex:82"))
        inventory["visuals"][0]["path"] = "assets/not-present.svg"
        conn.execute("UPDATE item_version SET answer_spec='{}' WHERE item_id=(SELECT id FROM item WHERE code=?)",
                     (q["code"],))
        issues = coverage_report(conn, inventory)["issues"]
        self.assertTrue(any(i["reason"] == "missing_item" and i["locator"] == "annex:82" for i in issues))
        self.assertTrue(any(i["reason"] == "missing_parts" and i["locator"] == q["locator"] for i in issues))
        self.assertTrue(any(i["reason"] == "missing_visual" and i["locator"] for i in issues))
        stale = coverage_report(conn, dict(inventory, source_sha256="changed"))
        self.assertFalse(any(t["practices"]["available"] for t in stale["targets"].values()))
        self.assertIn("version_mismatch", {i["reason"] for i in stale["issues"]})

    def test_thresholds_and_explanation_only(self) -> None:
        rows = self.store.conn.execute(
            "SELECT anchor, assessment_mode, min_evidence, threshold "
            "FROM knowledge_point ORDER BY ordinal"
        ).fetchall()
        modes = {row["anchor"]: (row["assessment_mode"], row["min_evidence"], row["threshold"]) for row in rows}
        self.assertEqual(modes["heat"], (0, 2, 0.75))
        for anchor in ("filament", "home", "earth", "fuse"):
            self.assertEqual(modes[anchor][0], 0, anchor)
            self.assertEqual(modes[anchor][1], 1, anchor)
            self.assertAlmostEqual(modes[anchor][2], 2 / 3, msg=anchor)
        for anchor in ("grid", "rcd", "energy", "water", "formula-sheet"):
            self.assertEqual(modes[anchor][0], 1, anchor)
            self.assertEqual(modes[anchor][1], 0, anchor)
            self.assertEqual(modes[anchor][2], 1.0, anchor)

    def test_auto_approval_and_exception_queue(self) -> None:
        conn = self.store.conn
        rows = conn.execute(
            "SELECT i.code AS code, i.status AS item_status, iv.id AS version_id, "
            "iv.status, iv.is_current, iv.reviewed_by, iv.review_note, iv.provenance "
            "FROM item i JOIN item_version iv ON iv.item_id=i.id ORDER BY i.id"
        ).fetchall()
        by_suffix = {}
        for row in rows:
            code = row["code"]
            suffix = ":".join(code.split(":")[-3:])
            by_suffix[suffix] = row
            review = json.loads(row["provenance"])["review"]
            self.assertEqual(review["rule_set"], "import-review-v1")
            self.assertEqual(review["decided_by"], "auto_rules")
            self.assertIsNone(row["reviewed_by"])
            self.assertTrue(review["checksum"].startswith("sha256:"))
            self.assertEqual(review["source_sha256"], hashlib.sha256(SRC.read_bytes()).hexdigest())
            if row["status"] == 4:
                self.assertEqual(row["is_current"], 1)
                self.assertEqual(review["decision"], AUTO_APPROVED)
                self.assertIn("answer_spec_scorable", review["rules_passed"])
                self.assertTrue(row["review_note"].startswith("auto-approved: import-review-v1"))
            else:
                self.assertEqual(row["status"], 3)
                self.assertEqual(row["is_current"], 0)
                self.assertEqual(review["decision"], PENDING_REVIEW)
                self.assertTrue(row["review_note"].startswith("pending review: import-review-v1"))
                self.assertTrue(review["exceptions"])

        auto_suffixes = {
            "ex:heat:1", "ex:filament:3", "ex:grid:6", "ex:home:7",
            "ex:earth:8", "ex:fuse:9", "ex:energy:11", "ex:water:12",
            "q:heat:1", "q:heat:2", "q:filament:6", "q:home:11", "q:earth:13", "q:fuse:15",
        }
        pending_expectations = {
            "q:filament:5": {"unscorable_item", "manual_drawing_grading"},
            "q:home:12": {"multi_subpart_without_rubric"},
            "q:earth:14": {"multi_subpart_without_rubric"},
            "q:fuse:16": {"multi_subpart_without_rubric"},
            "q:energy:19": {"wide_tolerance"},
            "q:energy:20": {"intermediate_fields"},
            "q:water:21": {"intermediate_fields", "wide_tolerance"},
            "q:water:22": {"intermediate_fields"},
        }
        actual_auto = {
            suffix for suffix, row in by_suffix.items() if row["status"] == 4
        }
        self.assertEqual(actual_auto, auto_suffixes)
        actual_pending = {
            suffix for suffix, row in by_suffix.items() if row["status"] == 3
        }
        self.assertEqual(actual_pending, set(pending_expectations))
        for suffix, expected_rules in pending_expectations.items():
            review = json.loads(by_suffix[suffix]["provenance"])["review"]
            actual_rules = {entry["rule"] for entry in review["exceptions"]}
            self.assertEqual(actual_rules, expected_rules, suffix)
        # Q5 keeps its retired item row while its version waits in the exception queue.
        self.assertEqual(by_suffix["q:filament:5"]["item_status"], 1)
        self.assertEqual(by_suffix["q:filament:5"]["status"], 3)

        # Visible practices only include auto-approved items; pending items are not selectable.
        approved_codes = {
            ":".join(row["item_code"].split(":")[-3:])
            for row in self.repos.items.approved_for_chapter(1, purpose=1)
        }
        self.assertEqual(
            approved_codes,
            {"q:heat:1", "q:heat:2", "q:filament:6", "q:home:11", "q:earth:13", "q:fuse:15"},
        )
        self.assertEqual(len(self.repos.items.approved_for_kp(1, purpose=1)), 2)
        self.assertEqual(len(self.repos.items.approved_for_kp(2, purpose=1)), 1)
        for kp_id in (4, 5, 6):
            self.assertEqual(len(self.repos.items.approved_for_kp(kp_id, purpose=1)), 1)
        for kp_id in (8, 9):
            self.assertEqual(len(self.repos.items.approved_for_kp(kp_id, purpose=1)), 0)

        report = build_report(conn, CHAPTER_CODE)
        self.assertEqual(report["counts"], {
            "total": 22,
            "auto_approved": 14,
            "teacher_approved": 0,
            "pending_review": 8,
            "rejected": 0,
            "retired": 1,
        })
        self.assertEqual(
            {entry["code"].rsplit(":", 3)[-1] for entry in report["pending_review"]},
            {"5", "12", "14", "16", "19", "20", "21", "22"},
        )
        advisory_rules = {(entry["code"].split(":")[-2], entry["rule"]) for entry in report["advisories"]}
        self.assertIn(("heat", "short_text_without_rubric"), advisory_rules)
        self.assertIn(("filament", "visual_reference_unbound"), advisory_rules)

        report_path = Path(self.tmp.name) / "review.json"
        written = write_report(conn, report_path, CHAPTER_CODE)
        self.assertEqual(written["counts"], report["counts"])
        self.assertEqual(json.loads(report_path.read_text())["counts"], report["counts"])

    def test_reseed_preserves_answer_progress_and_retired_q5(self) -> None:
        conn = self.store.conn
        session_id = self.repos.sessions.create(
            tenant_id=1, student_id=2, product_id=1, chapter_id=1,
            time_budget_s=2400, credits_charged=1,
            started_at=1_000_000, ends_at=3_400_000,
        )
        self.repos.progress.seed_for_chapter(2, 1)
        self.repos.progress.mark(2, 1, KPStatus.CURRENT)
        self.repos.progress.upsert(2, 1, correct_n=1, evidence_n=1, level=2 / 3, updated_at=123)
        base = dict(
            tenant_id=1, student_id=2, lesson_session_id=session_id, cycle=0,
            attempt_no=1, strategy=0, verdict=1, score=1.0, source=0,
            time_s=1.0, trace_id="t1", created_at=2_000_000,
        )
        self.repos.answers.insert(
            submission_id="reseed-q1", item_version_id=9,
            submitted='{"R":"4.0","P":"36","W":"8640"}', **base,
        )
        # Historical answer to a version that the new review contract marks pending.
        self.repos.answers.insert(
            submission_id="reseed-q12", item_version_id=14,
            submitted="meter measures energy", **base,
        )
        answers_before = [dict(row) for row in conn.execute("SELECT * FROM answer ORDER BY id")]
        progress_before = [dict(row) for row in conn.execute(
            "SELECT * FROM kp_progress ORDER BY student_id, kp_id"
        )]
        versions_before = {
            row["code"]: (row["id"], row["stem"], row["answer"])
            for row in conn.execute(
                "SELECT i.code, iv.id, iv.stem, iv.answer FROM item i "
                "JOIN item_version iv ON iv.item_id=i.id"
            )
        }
        q5_item = conn.execute("SELECT id, status FROM item WHERE code LIKE '%:q:filament:5'").fetchone()
        self.assertEqual(q5_item["status"], 1)
        q5_version_before = conn.execute(
            "SELECT status, is_current FROM item_version WHERE item_id=?", (q5_item["id"],)
        ).fetchone()

        seed_ch23(self.db)

        answers_after = [dict(row) for row in conn.execute("SELECT * FROM answer ORDER BY id")]
        self.assertEqual(answers_after, answers_before)
        progress_after = [dict(row) for row in conn.execute(
            "SELECT * FROM kp_progress ORDER BY student_id, kp_id"
        )]
        self.assertEqual(progress_after, progress_before)
        versions_after = {
            row["code"]: (row["id"], row["stem"], row["answer"])
            for row in conn.execute(
                "SELECT i.code, iv.id, iv.stem, iv.answer FROM item i "
                "JOIN item_version iv ON iv.item_id=i.id"
            )
        }
        self.assertEqual(versions_after, versions_before)
        q5_version_after = conn.execute(
            "SELECT status, is_current FROM item_version WHERE item_id=?", (q5_item["id"],)
        ).fetchone()
        self.assertEqual((q5_version_after["status"], q5_version_after["is_current"]),
                         (q5_version_before["status"], q5_version_before["is_current"]))
        self.assertEqual(conn.execute("SELECT status FROM item WHERE id=?", (q5_item["id"],)).fetchone()[0], 1)
        q1 = conn.execute("SELECT status, is_current FROM item_version WHERE id=9").fetchone()
        self.assertEqual((q1["status"], q1["is_current"]), (4, 1))
        q12 = conn.execute("SELECT status, is_current FROM item_version WHERE id=14").fetchone()
        self.assertEqual((q12["status"], q12["is_current"]), (3, 0))

    def test_migrate_legacy_review_and_preserve_teacher_decision(self) -> None:
        conn = self.store.conn
        # Simulate a legacy seeded database: all versions approved without provenance.review.
        legacy_provenance = {}
        for row in conn.execute("SELECT id, provenance FROM item_version ORDER BY id").fetchall():
            provenance = json.loads(row["provenance"])
            provenance.pop("review", None)
            legacy_provenance[row["id"]] = provenance
        with conn:
            for version_id, provenance in legacy_provenance.items():
                conn.execute(
                    "UPDATE item_version SET status=4, is_current=1, reviewed_by=1, "
                    "review_note='seeded from ch23 source', provenance=? WHERE id=?",
                    (json.dumps(provenance, ensure_ascii=False), version_id),
                )
            conn.execute("UPDATE knowledge_point SET min_evidence=2, threshold=.75 WHERE anchor='home'")
        session_id = self.repos.sessions.create(
            tenant_id=1, student_id=2, product_id=1, chapter_id=1,
            time_budget_s=2400, credits_charged=1,
            started_at=1_000_000, ends_at=3_400_000,
        )
        self.repos.progress.seed_for_chapter(2, 1)
        self.repos.answers.insert(
            submission_id="legacy-answer", tenant_id=1, student_id=2,
            lesson_session_id=session_id, item_version_id=9, cycle=0, attempt_no=1,
            strategy=0, submitted='{"R":"4.0"}', verdict=1, score=1.0, source=0,
            time_s=1.0, trace_id="t", created_at=2_000_000,
        )
        answers_before = [dict(row) for row in conn.execute("SELECT * FROM answer ORDER BY id")]
        progress_before = [dict(row) for row in conn.execute("SELECT * FROM kp_progress ORDER BY kp_id")]

        self.assertEqual(migrate_legacy_review(self.db), 22)
        self.assertEqual(migrate_legacy_review(self.db), 0)
        self.assertEqual([dict(row) for row in conn.execute("SELECT * FROM answer ORDER BY id")], answers_before)
        self.assertEqual([dict(row) for row in conn.execute("SELECT * FROM kp_progress ORDER BY kp_id")], progress_before)
        statuses = {
            ":".join(row["code"].split(":")[-3:]): (row["status"], row["is_current"], row["reviewed_by"])
            for row in conn.execute(
                "SELECT i.code, iv.status, iv.is_current, iv.reviewed_by FROM item i "
                "JOIN item_version iv ON iv.item_id=i.id"
            )
        }
        self.assertEqual(statuses["q:heat:1"], (4, 1, None))
        self.assertEqual(statuses["q:home:12"], (3, 0, None))
        home = conn.execute("SELECT assessment_mode, min_evidence, threshold FROM knowledge_point WHERE anchor='home'").fetchone()
        self.assertEqual((home["assessment_mode"], home["min_evidence"]), (0, 1))
        self.assertAlmostEqual(home["threshold"], 2 / 3)

        # A teacher-approved version survives a re-seed while content is unchanged.
        q12 = conn.execute(
            "SELECT iv.id, iv.provenance FROM item i JOIN item_version iv ON iv.item_id=i.id "
            "WHERE i.code LIKE '%:q:home:12'"
        ).fetchone()
        provenance = json.loads(q12["provenance"])
        provenance["review"].update(
            {"decision": "teacher_approved", "decided_by": "teacher"},
        )
        with conn:
            conn.execute(
                "UPDATE item_version SET status=4, is_current=1, reviewed_by=1, "
                "reviewed_at=100, review_note='teacher approved', provenance=? WHERE id=?",
                (json.dumps(provenance, ensure_ascii=False), q12["id"]),
            )
        seed_ch23(self.db)
        after = conn.execute(
            "SELECT status, is_current, reviewed_by, review_note FROM item_version WHERE id=?",
            (q12["id"],),
        ).fetchone()
        self.assertEqual(
            (after["status"], after["is_current"], after["reviewed_by"], after["review_note"]),
            (4, 1, 1, "teacher approved"),
        )
        # The teacher-approved practice now counts toward the KP threshold.
        home_after = conn.execute(
            "SELECT assessment_mode, min_evidence, threshold FROM knowledge_point WHERE anchor='home'"
        ).fetchone()
        self.assertEqual((home_after["assessment_mode"], home_after["min_evidence"]), (0, 2))
        self.assertAlmostEqual(home_after["threshold"], 0.75)

    def test_drawing_retired_for_new_and_existing_databases(self) -> None:
        conn = self.store.conn
        q5 = conn.execute("SELECT id FROM item WHERE code LIKE '%:q:filament:5'").fetchone()[0]
        self.assertEqual(len(self.repos.items.approved_for_kp(2, purpose=1)), 1)
        with conn:
            conn.execute("UPDATE item SET status=0 WHERE id=?", (q5,))
            conn.execute("UPDATE item_version SET gradeable=1 WHERE item_id=?", (q5,))
            conn.execute("UPDATE knowledge_point SET min_evidence=2, threshold=.75 WHERE id=2")
        before = self.repos.items.by_version_id(q5)
        retire_legacy_drawing(self.db)
        retire_legacy_drawing(self.db)
        self.assertEqual(len(self.repos.items.approved_for_kp(2, purpose=1)), 1)
        self.assertEqual(before["stem"], self.repos.items.by_version_id(q5)["stem"])
        self.assertEqual(self.repos.content.kp(2)["min_evidence"], 1)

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

    def test_original_mixed_versions_keep_source_and_legacy_storage(self):
        from api.view import input_spec_from_item
        from llm.numeric_grade import grade_numeric

        conn = self.store.conn
        for code, keys in (("filament:6", ["explanation"]), ("earth:13", ["explanation"]),
                           ("water:21", ["reason1", "reason2"])):
            row = conn.execute(
                "SELECT v.* FROM item_version v JOIN item i ON v.item_id=i.id WHERE i.code LIKE ?",
                ("%:q:" + code,),
            ).fetchone()
            spec = json.loads(row["answer_spec"])
            self.assertEqual([part["key"] for part in spec.pop("written")], keys)
            original = json.dumps(spec)
            with conn:
                conn.execute("UPDATE item_version SET answer_spec=? WHERE id=?", (original, row["id"]))
            item = self.repos.items.by_version_id(row["id"])
            public = input_spec_from_item(item)
            self.assertEqual([part["key"] for part in public["written"]], keys)
            self.assertNotIn("rubric", json.dumps(public))
            numbers = {f["key"]: str(f["value"]) for f in spec["fields"]}
            self.assertEqual(grade_numeric(item, json.dumps(numbers)).verdict, Verdict.PARTIAL)
            stored = conn.execute("SELECT * FROM item_version WHERE id=?", (row["id"],)).fetchone()
            self.assertEqual(stored["answer_spec"], original)
            for key in ("version", "source_refs", "stem", "answer"):
                self.assertEqual(stored[key], row[key])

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

    def test_stale_session_expiry_semantics(self) -> None:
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
        # overdue active 不能被静默过期：仍返回 active，等待 summary 结算。
        self.assertEqual(self.repos.sessions.expire_stale(10_000_000), 0)
        active = self.repos.sessions.get_active(2, 1)
        self.assertIsNotNone(active)
        self.assertEqual(active["id"], session_id)
        self.assertEqual(active["status"], 1)

        # 从未开始的 stale scheduled 才会被清理为 expired。
        self.store.conn.execute(
            "INSERT INTO lesson_session("
            "id,tenant_id,student_id,product_id,chapter_id,status,started_at,"
            "ends_at,time_budget_s,credits_charged,created_at,updated_at"
            ") VALUES (900,1,2,1,1,0,NULL,NULL,2400,0,0,0)"
        )
        self.store.conn.commit()
        self.assertEqual(self.repos.sessions.expire_stale(10_000_000), 1)
        scheduled = self.repos.sessions.get(900)
        self.assertEqual(scheduled["status"], 4)
        self.assertEqual(self.repos.sessions.get_active(2, 1)["id"], session_id)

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


    def test_answer_same_item_across_lessons_allowed(self) -> None:
        first_session = self.repos.sessions.create(
            tenant_id=1, student_id=2, product_id=1, chapter_id=1,
            time_budget_s=2400, credits_charged=1,
            started_at=1_000_000, ends_at=3_400_000,
        )
        base = dict(
            tenant_id=1, student_id=2, item_version_id=9, cycle=0,
            attempt_no=1, strategy=0, submitted="old", verdict=int(Verdict.INCORRECT),
            score=0.0, source=0, time_s=1.0, trace_id="t1", created_at=2_000_000,
        )
        first_id = self.repos.answers.insert(
            submission_id="lesson1-sub", lesson_session_id=first_session, **base
        )
        self.repos.sessions.update(first_session, status=3, updated_at=3_000_000)
        second_session = self.repos.sessions.create(
            tenant_id=1, student_id=2, product_id=1, chapter_id=1,
            time_budget_s=2400, credits_charged=1,
            started_at=4_000_000, ends_at=6_400_000,
        )
        second_kwargs = dict(base)
        second_kwargs.update(
            submitted="new", verdict=int(Verdict.CORRECT), score=1.0,
            trace_id="t2", created_at=5_000_000,
        )
        second_id = self.repos.answers.insert(
            submission_id="lesson2-sub", lesson_session_id=second_session, **second_kwargs
        )
        self.assertNotEqual(first_id, second_id)
        rows = self.store.conn.execute(
            "SELECT lesson_session_id, submitted, verdict FROM answer ORDER BY id"
        ).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["lesson_session_id"], second_session)
        self.assertEqual(rows[1]["submitted"], "new")

    def test_prepare_restores_current_kp_cycle_strategy(self) -> None:
        self.repos.progress.seed_for_chapter(2, 1)
        self.repos.progress.mark(2, 1, KPStatus.CURRENT)
        self.repos.progress.upsert(2, 1, cycle=1, strategy=1, updated_at=123)
        ctx = RunContext(
            trace_id="trace-test", thread_id="2:1:1", lesson_session_id=1,
            kp_id=None, step="prepare", purpose="prepare",
        )
        out = prepare(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1},
            repos=self.repos,
            ctx=ctx,
        )
        self.assertEqual(out["kp_id"], 1)
        self.assertEqual(out["strategy"], 1)
        self.assertEqual(out["cycle"], 1)

    def test_commit_step_atomic_idempotent_and_rollback(self) -> None:
        session_id = self.repos.sessions.create(
            tenant_id=1, student_id=2, product_id=1, chapter_id=1,
            time_budget_s=2400, credits_charged=1,
            started_at=1_000_000, ends_at=3_400_000,
        )
        answer = dict(
            submission_id="step-sub-1", tenant_id=1, student_id=2,
            lesson_session_id=session_id, item_version_id=9, cycle=0,
            attempt_no=1, strategy=0, submitted='{"R":"4.0","P":"36","W":"8640"}',
            verdict=int(Verdict.CORRECT), score=1.0, source=0, time_s=1.0,
            trace_id="trace-step", created_at=2_000_000,
        )
        event = dict(
            tenant_id=1, student_id=2, lesson_session_id=session_id,
            client_event_id="step-sub-1", name=int(EventName.ANSWER_SUBMITTED),
            props="{}", source=2, trace_id="trace-step", created_at=2_000_000,
        )
        first = self.store.commit_step(answer=answer, kp_id=1, event=event)
        second = self.store.commit_step(answer=answer, kp_id=1, event=event)
        self.assertTrue(first["new_answer"])
        self.assertFalse(second["new_answer"])
        self.assertEqual(first["evidence_n"], 1)
        self.assertAlmostEqual(first["level"], 2 / 3)
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 1)
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM event").fetchone()[0], 1)
        progress = self.repos.progress.get(2, 1)
        self.assertEqual(progress["correct_n"], 1)
        self.assertEqual(progress["evidence_n"], 1)

        # 事务回滚：kp 不存在时 answer/event 都不应残留。
        bad_answer = dict(answer, submission_id="step-sub-bad", created_at=2_000_001)
        with self.assertRaises(ValueError):
            self.store.commit_step(answer=bad_answer, kp_id=9999)
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0], 1)
        self.assertEqual(self.store.conn.execute("SELECT COUNT(*) FROM event").fetchone()[0], 1)

    def test_memory_merge_semantics(self) -> None:
        base = dict(
            tenant_id=1, student_id=2, kp_id=1, kind=0, memory_key="mis:1",
            structured=None, source=0, status=0,
        )
        self.repos.memory.upsert(
            content="same", confidence=0.5, evidence_count=1, last_seen_at=10, **base
        )
        self.repos.memory.upsert(
            content="same", confidence=0.7, evidence_count=1, last_seen_at=20, **base
        )
        row = self.repos.memory.list(2, kind=0)[0]
        self.assertEqual(row["evidence_count"], 2)
        self.assertAlmostEqual(row["confidence"], 0.7)

        self.repos.memory.upsert(
            content="changed", confidence=0.6, evidence_count=1, last_seen_at=30, **base
        )
        row = self.repos.memory.list(2, kind=0)[0]
        self.assertEqual(row["content"], "changed")
        self.assertEqual(row["evidence_count"], 1)
        self.assertAlmostEqual(row["confidence"], 0.7)

        pref = dict(
            tenant_id=1, student_id=2, kind=1, memory_key="pref:1",
            structured=None, evidence_count=1, last_seen_at=40,
        )
        self.repos.memory.upsert(
            content="pref", confidence=0.9, source=2, status=1, **pref
        )
        self.repos.memory.upsert(
            content="pref", confidence=0.5, source=0, status=0, **pref
        )
        row = self.repos.memory.list(2, kind=1)[0]
        self.assertEqual(row["status"], 1)
        self.assertAlmostEqual(row["confidence"], 0.9)

    def test_load_pack_not_crowded_by_summaries(self) -> None:
        for i in range(10):
            self.repos.memory.upsert(
                tenant_id=1, student_id=2, kind=3,
                memory_key=f"lesson_summary:{i}", content=f"summary {i}",
                structured=None, confidence=1.0, evidence_count=1,
                source=0, status=1, chapter_id=1, last_seen_at=200 + i,
            )
        self.repos.memory.upsert(
            tenant_id=1, student_id=2, kind=0, kp_id=1,
            memory_key="mis:1", content="misconception", structured=None,
            confidence=0.8, evidence_count=1, source=0, status=1,
            chapter_id=1, last_seen_at=100,
        )
        self.repos.memory.upsert(
            tenant_id=1, student_id=2, kind=2, kp_id=1,
            memory_key="strategy_effect:1:0", content="strategy", structured=None,
            confidence=0.8, evidence_count=1, source=0, status=1,
            chapter_id=1, last_seen_at=101,
        )
        self.repos.memory.upsert(
            tenant_id=1, student_id=2, kind=1, memory_key="pref:1",
            content="pref", structured=None, confidence=0.9, evidence_count=1,
            source=2, status=1, last_seen_at=102,
        )
        rows = self.repos.memory.load_pack(2, 1, limit=10)
        self.assertLessEqual(len(rows), 10)
        kinds = {row["kind"] for row in rows}
        self.assertTrue({0, 1, 2, 3}.issubset(kinds))
        self.assertEqual(sum(1 for row in rows if row["kind"] == 3), 2)
        self.assertTrue(any(row["memory_key"] == "lesson_summary:9" for row in rows))


if __name__ == "__main__":
    unittest.main()
