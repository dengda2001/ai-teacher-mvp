"""Generic source-structure fallback for chapters without export lesson_blocks."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import app.source_units as su
from app.course_import import ensure_source_lesson_blocks, read_course, stage_course
from app.seed import seed_ch23

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "data/bank-review-v3/review.sqlite"

FIXTURE_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Fallback fixture</title></head>
<body><main id="main">
<section class="section" id="topic" aria-labelledby="topic-title">
  <div class="section-heading"><div>
    <h2 id="topic-title">Fallback topic</h2>
    <p>An introduction paragraph.</p>
  </div></div>
  <div class="card teaching">
    <h3>Key idea</h3>
    <ul class="key-points"><li>First point with x<sup>2</sup>.</li><li>Second point.</li></ul>
    <figure><svg role="img" aria-label="Diagram with accessible label"><path d="M0 0"/></svg></figure>
  </div>
  <article class="card calc-card"><span class="calculation-title">Example 1 · Not teaching block</span>
    <h3>Example title</h3><p>Example stem.</p>
    <details class="solution"><summary>Show</summary><div class="details-body"><p>Secret answer.</p></div></details>
  </article>
</section>
</main></body></html>
"""


class SourceImportFallbackTests(unittest.TestCase):
    def _make_review_db(self, path: Path, content: dict) -> None:
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(
                """
                CREATE TABLE chapter (id TEXT PRIMARY KEY, subject TEXT, path TEXT UNIQUE,
                    sha256 TEXT, flags TEXT, content TEXT);
                CREATE TABLE worked_example (id TEXT PRIMARY KEY, chapter_id TEXT, origin TEXT,
                    section_id TEXT, skill_id TEXT, stem TEXT, answer TEXT, media TEXT, payload TEXT);
                CREATE TABLE candidate (id TEXT PRIMARY KEY, chapter_id TEXT, origin TEXT,
                    locator TEXT, kind TEXT, stem TEXT, answer TEXT, payload TEXT, extracted_spec TEXT,
                    flags TEXT, section_id TEXT, skill_id TEXT, media TEXT, numeric_audit TEXT,
                    teaching TEXT);
                """
            )
            conn.execute(
                "INSERT INTO chapter VALUES (?,?,?,?,?,?)",
                (
                    "demo-topic", "Chem", "Chem/fixture.html", content["sha256"], "[]",
                    json.dumps(content["chapter_content"], ensure_ascii=False),
                ),
            )
            conn.commit()

    def test_missing_export_blocks_fall_back_to_source_units_and_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "books"
            (root / "Chem").mkdir(parents=True)
            source = root / "Chem" / "fixture.html"
            source.write_text(FIXTURE_HTML, encoding="utf-8")
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            chapter_content = {
                "chapter": {"id": "demo-topic", "rel_path": "Chem/fixture.html", "title": "Demo Topic"},
                "knowledge_points": [{
                    "id": "demo-topic#topic", "anchor": "topic", "title": "Topic",
                    "ordinal": 1, "chapter_id": "demo-topic",
                }],
                "lesson_blocks": [],
                "equations": [{
                    "id": "demo-topic:e-orphan", "chapter_id": "demo-topic",
                    "knowledge_point_id": "demo-topic#_unsectioned", "ordinal": 1,
                    "kind": "equation", "text": "x = 1",
                }],
                "examples": [],
                "visuals": [],
            }
            review = Path(tmp) / "review.sqlite"
            self._make_review_db(
                review,
                {"sha256": digest, "chapter_content": chapter_content},
            )
            plan = {
                "chapter_id": "demo-topic",
                "sha256": digest,
                "subject_code": "chemistry",
                "subject_name": "Chemistry",
                "ordinal": 1,
                "skills": ["topic"],
                "practice": {},
            }
            bundle = read_course(review, plan, source_root=root)
            blocks = bundle["content"]["lesson_blocks"]
            self.assertTrue(blocks)
            self.assertTrue(all(b.get("source_origin") == "source-units-fallback" for b in blocks))
            texts = "\n".join(b["text"] for b in blocks)
            self.assertIn("An introduction paragraph.", texts)
            self.assertIn("First point with x^{2}.", texts)
            self.assertIn("Diagram with accessible label", texts)
            self.assertNotIn("Secret answer", texts)
            self.assertNotIn("Example stem", texts)
            kinds = {b["kind"] for b in blocks}
            self.assertTrue({1, 2, 3}.issubset(kinds))

            db = Path(tmp) / "course.sqlite"
            seed_ch23(db)
            with closing(sqlite3.connect(db)) as conn:
                conn.row_factory = sqlite3.Row
                report = stage_course(conn, bundle, source_root=root)
                self.assertEqual(report["plan"]["mode"], "structured")
                cid = report["chapter_id"]
                rows = conn.execute(
                    "SELECT b.kind, b.text, b.payload FROM lesson_block b "
                    "JOIN knowledge_point k ON k.id=b.knowledge_point_id "
                    "WHERE k.chapter_id=? ORDER BY b.ordinal",
                    (cid,),
                ).fetchall()
                self.assertEqual(len(rows), len(blocks))
                self.assertIn(1, [int(r["kind"]) for r in rows])
                self.assertTrue(any("source-units-fallback" in (r["payload"] or "") for r in rows))
                version = conn.execute(
                    "SELECT lpv.id, sss.source_sha256 FROM lesson_plan_version lpv "
                    "JOIN source_structure_snapshot sss ON sss.id=lpv.snapshot_id "
                    "WHERE lpv.chapter_id=? AND lpv.is_current=1",
                    (cid,),
                ).fetchone()
                self.assertIsNotNone(version)
                self.assertEqual(version["source_sha256"], digest)
                self.assertEqual(
                    [entry["id"] for entry in report["unplaced_content"]],
                    ["demo-topic:e-orphan"],
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM equation WHERE code='demo-topic:e-orphan'"
                    ).fetchone()[0],
                    0,
                )

    def test_existing_lesson_blocks_are_not_replaced(self) -> None:
        content = {
            "chapter": {"id": "demo-topic", "rel_path": "missing.html", "title": "Demo"},
            "knowledge_points": [{"id": "demo-topic#topic", "anchor": "topic", "title": "Topic"}],
            "lesson_blocks": [{
                "id": "keep-1", "chapter_id": "demo-topic",
                "knowledge_point_id": "demo-topic#topic", "ordinal": 1,
                "kind": "teaching", "text": "Existing exported block.",
            }],
        }
        plan = {"chapter_id": "demo-topic", "sha256": "0" * 64, "skills": ["topic"], "practice": {}}
        added = ensure_source_lesson_blocks(content, plan, source_root=ROOT)
        self.assertEqual(added, 0)
        self.assertEqual(len(content["lesson_blocks"]), 1)
        self.assertEqual(content["lesson_blocks"][0]["text"], "Existing exported block.")

    @unittest.skipUnless(BANK.exists(), "requires the local V3 review snapshot")
    def test_real_empty_export_chapters_import_generically(self) -> None:
        import app.lesson_plan as lp
        from app.plan_store import resolve_source_path
        from app.seed import seed_ch23

        with closing(sqlite3.connect(BANK)) as review:
            review.row_factory = sqlite3.Row
            for chapter_id, subject, subject_name in (
                ("maths-1-real-numbers", "maths", "Mathematics"),
                ("ch18-static-electricity", "physics", "Physics"),
            ):
                with self.subTest(chapter=chapter_id):
                    row = review.execute(
                        "SELECT * FROM chapter WHERE id=?", (chapter_id,)
                    ).fetchone()
                    content = json.loads(row["content"])
                    source = resolve_source_path(content["chapter"]["rel_path"])
                    self.assertIsNotNone(source)
                    structure = su.read_source_structure(source, root=ROOT)
                    plan = lp.build_default_plan(structure)
                    targets = {t["target"] for t in plan["targets"] if t.get("segments")}
                    skills = [
                        kp["anchor"] for kp in content["knowledge_points"]
                        if kp.get("anchor") in targets
                    ]
                    self.assertTrue(skills)
                    config = {
                        "chapter_id": chapter_id,
                        "sha256": row["sha256"],
                        "subject_code": subject,
                        "subject_name": subject_name,
                        "ordinal": 1,
                        "skills": skills,
                        "practice": {},
                    }
                    bundle = read_course(BANK, config)
                    self.assertTrue(bundle["content"]["lesson_blocks"])
                    with tempfile.TemporaryDirectory() as tmp:
                        db = Path(tmp) / "course.sqlite"
                        seed_ch23(db)
                        with closing(sqlite3.connect(db)) as conn:
                            conn.row_factory = sqlite3.Row
                            report = stage_course(conn, bundle)
                            self.assertEqual(report["plan"]["mode"], "structured")
                            self.assertTrue(report["coverage"]["targets"])
                            titles = [
                                r[0] for r in conn.execute(
                                    "SELECT title FROM knowledge_point WHERE chapter_id=?",
                                    (report["chapter_id"],),
                                )
                            ]
                            self.assertTrue(all(titles))


if __name__ == "__main__":
    unittest.main()
