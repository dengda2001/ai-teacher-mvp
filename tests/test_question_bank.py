"""Offline import checks with synthetic material only."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from app.question_bank import build, review_flags


class BankTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.books = self.root / "books"
        (self.books / "didnt check").mkdir(parents=True)
        with closing(sqlite3.connect(self.root / "corpus.sqlite")) as db:
            db.execute("CREATE TABLE answer_spec(question_id TEXT)")
        self.rows = []
        for name in ["ch1_a.html", "didnt check/ch1_a.html", "ch3+4_b.html"]:
            cid = name.split(".")[0]
            text = f"""<article class="card exam-card"><p>{Path(name).name} &lt;tag&gt;</p>
                <details class="solution"><summary>Show</summary>secret</details></article>"""
            (self.books / name).write_text(text)
            self.rows.append(dict(chapter=dict(id=cid, rel_path=name), knowledge_points=[],
                                  examples=[], visuals=[], questions=[]))

    def run_import(self, name):
        (self.root / "corpus.jsonl").write_text(
            "\n".join(map(json.dumps, self.rows)), encoding="utf-8")
        return build(self.books, self.root, self.root / name)

    def test_dedup_isolation_and_replay(self):
        report = self.run_import("one")
        self.assertEqual(report, self.run_import("two"))
        self.assertEqual(len(report["chapters"]), 2)
        self.assertEqual(report["unmatched_physics_numbers"], [2])
        self.assertEqual(report["files"][-1]["canonical"], "ch1_a.html")
        with self.assertRaises(FileExistsError):
            self.run_import("one")
        with closing(sqlite3.connect(self.root / "one/review.sqlite")) as db:
            rows = db.execute("SELECT chapter_id,stem,answer,status FROM candidate").fetchall()
            self.assertEqual(len(rows), 2)
            for chapter, stem, answer, status in rows:
                self.assertIn(chapter, stem)
                self.assertNotIn("secret", stem)
                self.assertEqual((answer, status), ("secret", "pending"))
        page = (self.root / "one/chapter-1.html").read_text()
        self.assertIn("&lt;tag&gt;", page)
        self.assertNotIn("<tag>", page)

    def test_reject_foreign_question(self):
        self.rows[0]["questions"] = [dict(id="x", chapter_id="different")]
        with self.assertRaisesRegex(ValueError, "Cross-chapter"):
            self.run_import("invalid")

    def test_missing_answer_and_written_requirement(self):
        flags = review_flags(dict(question="Calculate and explain.", kind="numeric"), None, "x")
        self.assertIn("missing_answer", flags)
        self.assertIn("check_written_part", flags)

    def test_sections_parts_and_review_queue(self):
        # A worksheet can supply the source location without identifying the tested skill.
        row = self.rows[0]
        cid = row["chapter"]["id"]
        row["knowledge_points"] = [
            dict(id=f"{cid}#{k}", anchor=k, title=None) for k in ("workbook", "energy")
        ]
        row["questions"] = [dict(id=f"{cid}:q1", chapter_id=cid, qnum="1",
                                 knowledge_point_id=f"{cid}#workbook", kind="numeric",
                                 question="(a) First (b) Next", answer="(a) 10 (b) 20")]
        row["visuals"] = [dict(id="asset", kind="svg", owner_key=f"{cid}:q1",
                               owner_kind="question", path="assets/missing.svg")]
        row["examples"] = [dict(id=f"{cid}:ex", question="Example", answer="Method",
                                knowledge_point_id=f"{cid}#energy", chapter_id=cid)]
        report = self.run_import("bank")
        self.assertIn("missing_assets", report["chapters"][0]["flags"])
        with closing(sqlite3.connect(self.root / "bank/review.sqlite")) as db:
            self.assertEqual(db.execute(
                "SELECT section_id,skill_id FROM candidate WHERE origin='export'"
            ).fetchone(), (f"{cid}#workbook", None))
            self.assertEqual(db.execute(
                "SELECT examples,practices FROM skill_coverage WHERE anchor='energy'"
            ).fetchone(), (1, 0))
            self.assertEqual(db.execute(
                "SELECT ordinal,reference,status FROM proposed_part WHERE candidate_id=? ORDER BY ordinal",
                (f"{cid}:q1",)
            ).fetchall(), [(1, "10", "pending"), (2, "20", "pending")])
        page = (self.root / "bank/chapter-1.html").read_text()
        self.assertIn("assets/missing.svg", page)
        self.assertIn("逐问评分建议", page)
        self.assertIn("chapter-1.html#" + cid + ":q1", (self.root / "bank/issues.html").read_text())

    def test_supplementary_anchor_requires_enclosing_section(self):
        from app.bank_links import section_for, source_locations, teaching_constraints
        from app.ch23_source import CHAPTER_CODE, Dom
        dom = Dom()
        dom.feed('<section id="forces"><article id="q1"></article></section><article id="q2"></article>')
        loc = source_locations(dom.root, [dict(id="ch#forces", anchor="forces")])
        sections = {"ch#forces": "forces"}
        self.assertEqual(section_for(dict(anchor="q1"), loc, sections), ("ch#forces", "ch#forces"))
        self.assertEqual(section_for(dict(anchor="q2"), loc, sections), (None, None))
        self.assertEqual(teaching_constraints(CHAPTER_CODE + ":filament:5")["restriction"],
                         "retired_drawing")
        self.assertEqual(teaching_constraints(CHAPTER_CODE + ":energy:19")["exposure_family"],
                         teaching_constraints(CHAPTER_CODE + ":water:21")["exposure_family"])

    def test_annotations_require_current_stem_and_local_skill(self):
        import hashlib
        from app.bank_classify import add_review_annotations

        self.rows[0]["knowledge_points"] = [
            dict(id="ch1_a#speed", anchor="speed", title="Speed"),
            dict(id="ch1_a#review", anchor="review", title="Review"),
        ]
        self.rows[2]["knowledge_points"] = [
            dict(id="ch3+4_b#work", anchor="work", title="Work")
        ]
        self.run_import("annotations")
        with closing(sqlite3.connect(self.root / "annotations/review.sqlite")) as db:
            key, stem = db.execute("SELECT id,stem FROM candidate WHERE chapter_id='ch1_a'").fetchone()
            row = dict(id=key, skill_id="ch1_a#speed", reason="speed cue",
                       stem_sha256=hashlib.sha256(stem.encode()).hexdigest())
            for bad in (dict(row, stem_sha256="changed"), dict(row, skill_id="ch3+4_b#work"),
                        dict(row, skill_id="ch1_a#review")):
                with self.assertRaises(ValueError):
                    add_review_annotations(db, [bad], {key: []})
            results = {key: []}
            self.assertEqual(add_review_annotations(db, [row], results), 1)
            self.assertEqual(results[key][0]["method"], "agent")
            with self.assertRaises(ValueError):
                add_review_annotations(db, [row], results)
