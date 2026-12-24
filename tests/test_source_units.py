"""T43.1 source structure, diagnostics, legacy compatibility, and fixtures."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import app.source_units as su
from app.ch23_source import Dom as LegacyDom
from app.ch23_source import find_all as legacy_find_all
from app.seed import seed_ch23
from infra.sqlite import open_store

ROOT = Path(__file__).resolve().parents[1]
PHYSICS_SRC = ROOT / "data/source/ch23.html"
MATHS_SRC = ROOT / "data/source/new-book/didnt check/Maths/7. financial_maths.html"
LESSON_STRUCT = ROOT / "data/lesson_struct.json"
FIXTURES = ROOT / "tests/fixtures/t43"
BANK = ROOT / "data/bank-review-v3/review.sqlite"

PHYSICS_TARGET = "filament"
MATHS_TARGET = "compound"


def _structure(source: Path) -> dict:
    return su.read_source_structure(source, root=ROOT)


def _by_kind(structure: dict, kind: str, target: str | None = None) -> list[dict]:
    return [
        unit for unit in structure["units"]
        if unit["kind"] == kind and (target is None or unit["target"] == target)
    ]


def _children(structure: dict, unit: dict) -> list[dict]:
    by_id = {u["unit_id"]: u for u in structure["units"]}
    return [by_id[cid] for cid in unit["children"]]


class SourceStructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.physics = _structure(PHYSICS_SRC)
        cls.maths = _structure(MATHS_SRC)

    def test_physics_experiment_structure_is_located_and_preserved(self) -> None:
        structure = self.physics
        self.assertEqual(structure["status"], "ok")
        self.assertEqual(structure["source"]["path"], "data/source/ch23.html")
        self.assertEqual(
            structure["source"]["sha256"],
            hashlib.sha256(PHYSICS_SRC.read_bytes()).hexdigest(),
        )
        experiment = next(
            unit for unit in structure["units"]
            if unit["kind"] == "experiment" and unit["target"] == PHYSICS_TARGET
        )
        children = _children(structure, experiment)
        self.assertEqual([c["kind"] for c in children], ["heading", "note", "figure", "list"])
        heading, safety, figure, method = children
        self.assertEqual(heading["text"], "Experiment: measure the bulb’s current and voltage")
        self.assertTrue(safety["text"].startswith("Safety: Use a low-voltage supply"))
        self.assertEqual(safety["variant"], "safety")
        self.assertIn("Measuring the current through a filament bulb", figure["text"])
        self.assertIn("A fixed low-voltage DC supply", figure["content"]["description"])
        self.assertTrue(figure["content"]["available"])
        self.assertEqual(figure["content"]["media"][0]["kind"], "svg")
        self.assertEqual(method["variant"], "method")
        self.assertTrue(method["content"]["ordered"])
        self.assertEqual(method["content"]["item_count"], 6)
        items = _children(structure, method)
        self.assertEqual([u["kind"] for u in items], ["list_item"] * 6)
        self.assertEqual(len({u["unit_id"] for u in items}), 6)
        for unit in [experiment, heading, safety, figure, method, *items]:
            self.assertEqual(unit["target"], PHYSICS_TARGET)
            self.assertEqual(unit["locator"]["path"], "data/source/ch23.html")
            self.assertGreater(unit["locator"]["line"], 0)
            self.assertGreater(unit["locator"]["column"], 0)
            self.assertGreater(unit["locator"]["element"], 0)
        for unit in (heading, safety, figure, method):
            self.assertEqual(unit["parent"], experiment["unit_id"])
        for item in items:
            self.assertEqual(item["parent"], method["unit_id"])
        # Every unit has a unique structural identity independent of display labels.
        ids = [u["unit_id"] for u in structure["units"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(u["unit_id"] == u["structure_path"] for u in structure["units"]))
        # Figure captions are preserved separately from the experiment's title/desc figure.
        caption_figures = [
            u for u in _by_kind(structure, "figure", PHYSICS_TARGET)
            if u["content"]["caption"].startswith("Figure 23.1")
        ]
        self.assertEqual(len(caption_figures), 1)
        # Tables preserve headers, rows, and row/cell locators.
        table = next(
            u for u in structure["units"]
            if u["kind"] == "table" and u["target"] == "heat"
        )
        self.assertEqual(table["content"]["caption"], "Symbols and units")
        self.assertEqual(table["content"]["headers"], ["Quantity", "Symbol", "Unit"])
        self.assertIsNotNone(table["content"]["header_locator"])
        self.assertEqual(len(table["content"]["header_cell_locators"]), 3)
        self.assertEqual(len(table["content"]["rows"]), 6)
        self.assertEqual(len(table["content"]["row_locators"]), 6)
        self.assertEqual(len(table["content"]["cell_locators"][0]), 3)
        self.assertTrue(all(loc["element"] > 0 for loc in table["content"]["row_locators"]))
        # Display ordinals are metadata, not identities.
        example = next(u for u in structure["units"] if u["kind"] == "example")
        self.assertEqual(example["content"]["label"], "Worked example 1")
        self.assertEqual(example["content"]["number"], 1)
        self.assertNotIn("Worked example", example["unit_id"])
        question = next(u for u in structure["units"] if u["kind"] == "question")
        self.assertEqual(question["content"]["number"], 1)
        self.assertEqual(question["content"]["title"], "A small heater")
        self.assertNotIn("small heater", question["unit_id"])
        # Accessible references are resolved to units.
        section = next(u for u in structure["units"] if u["kind"] == "section" and u["anchor"] == "filament")
        self.assertTrue(any(ref["relation"] == "aria-labelledby" and ref["unit_id"] for ref in section["references"]))

    def test_maths_compound_structure_preserves_superscripts_and_solution_boundaries(self) -> None:
        structure = self.maths
        self.assertEqual(structure["status"], "ok")
        self.assertEqual(
            structure["source"]["path"],
            "data/source/new-book/didnt check/Maths/7. financial_maths.html",
        )
        compound = [u for u in structure["units"] if u["target"] == MATHS_TARGET]
        key_points = next(u for u in compound if u["kind"] == "list" and u["variant"] == "key-points")
        items = _children(structure, key_points)
        self.assertEqual(len(items), 5)
        self.assertIn("F = P(1 + i)^{n}", items[1]["text"])
        theory_eq = next(
            u for u in compound
            if u["kind"] == "equation" and u["visibility"] == "student" and u["variant"] == "equation"
        )
        self.assertIn("F = Pq^{n}", theory_eq["text"])
        self.assertIn("P(1 + i)^{n}", theory_eq["text"])
        example = next(u for u in compound if u["kind"] == "example")
        self.assertEqual(example["content"]["label"], "Worked example 3")
        self.assertEqual(example["content"]["number"], 3)
        self.assertEqual(len(example["content"]["solution_unit_ids"]), 1)
        self.assertNotIn("€14,547.52", example["text"])
        solution = next(u for u in compound if u["unit_id"] == example["content"]["solution_unit_ids"][0])
        self.assertEqual(solution["role"], "solution")
        self.assertEqual(solution["visibility"], "teacher")
        steps = _children(structure, solution)
        self.assertEqual([step["variant"] for step in steps], ["step", "step", "step"])
        self.assertTrue(all(step["visibility"] == "teacher" for step in steps))
        trailing = next(u for u in compound if u["kind"] == "equation" and u["parent"] == example["unit_id"])
        self.assertEqual(trailing["visibility"], "teacher")
        self.assertIn("1.04^{2}", trailing["text"])
        question = next(u for u in compound if u["kind"] == "question")
        self.assertEqual(question["content"]["number"], 5)
        self.assertEqual(question["content"]["title"], "A change in the annual rate")
        self.assertIn("Workbook · Chapter 7", question["content"]["source_label"])
        self.assertNotIn("€18,290.48", question["text"])
        self.assertEqual(len(question["content"]["solution_unit_ids"]), 1)
        q_solution = next(u for u in compound if u["unit_id"] == question["content"]["solution_unit_ids"][0])
        self.assertEqual(q_solution["visibility"], "teacher")
        answer = next(u for u in compound if u["variant"] == "answer")
        self.assertEqual(answer["visibility"], "teacher")
        # No student-visible content unit carries the worked/practice answers.
        student_content = [
            u["text"] for u in compound
            if u["role"] == "content" and u["visibility"] == "student"
        ]
        self.assertFalse(any("€18,290.48" in text for text in student_content))
        self.assertFalse(any(
            "€14,547.52" in u["text"]
            for u in compound
            if u["kind"] == "paragraph" and u["visibility"] == "student"
        ))

    def test_same_digest_repeats_identity_and_order(self) -> None:
        first = _structure(PHYSICS_SRC)
        second = _structure(PHYSICS_SRC)
        self.assertEqual(first, second)
        self.assertEqual([u["order"] for u in first["units"]], list(range(1, len(first["units"]) + 1)))
        maths = _structure(MATHS_SRC)
        self.assertEqual(maths, _structure(MATHS_SRC))

    def test_element_indices_match_legacy_dom_traversal(self) -> None:
        for source in (PHYSICS_SRC, MATHS_SRC):
            html = source.read_text(encoding="utf-8", errors="replace")
            legacy = LegacyDom()
            legacy.feed(html)
            legacy.close()
            old_nodes = legacy_find_all(legacy.root)
            root = su._parse_html(html)
            new_nodes: list[su.Element] = []

            def walk(node: su.Element) -> None:
                for child in node.children:
                    new_nodes.append(child)
                    if child.tag != "#text":
                        walk(child)

            walk(root)
            self.assertEqual(len(old_nodes), len(new_nodes), source.name)
            for old, new in zip(old_nodes, new_nodes):
                self.assertEqual(old.tag, new.tag, source.name)
                self.assertEqual(old.attrs, new.attrs, source.name)
                if old.tag == "#text":
                    self.assertEqual(old.text, new.text, source.name)

    def test_minimal_fixtures_match_committed_units(self) -> None:
        for stem in ("minimal_physics_experiment", "minimal_maths_compound"):
            html_path = FIXTURES / f"{stem}.html"
            json_path = FIXTURES / f"{stem}.units.json"
            expected = json.loads(json_path.read_text(encoding="utf-8"))
            actual = _structure(html_path)
            self.assertEqual(actual, expected, stem)
            self.assertEqual(actual["status"], "ok", stem)
            self.assertEqual(actual["diagnostics"], [], stem)
        physics = json.loads((FIXTURES / "minimal_physics_experiment.units.json").read_text())
        experiment = next(u for u in physics["units"] if u["kind"] == "experiment")
        self.assertEqual(len(experiment["children"]), 4)
        maths = json.loads((FIXTURES / "minimal_maths_compound.units.json").read_text())
        self.assertTrue(any("^{n}" in u["text"] for u in maths["units"]))
        self.assertTrue(any(u["role"] == "solution" and u["visibility"] == "teacher" for u in maths["units"]))


class DiagnosticTests(unittest.TestCase):
    def test_missing_image_duplicate_anchor_and_unknown_embeds_have_locators(self) -> None:
        html = """<!doctype html><html><body><main><section id="demo">
<figure><img src="missing.png"><figcaption>Missing figure caption</figcaption></figure>
<figure></figure>
<p id="dup">First duplicate anchor</p>
<div id="dup"><iframe src="https://example.test/embed"></iframe><canvas></canvas></div>
</section></main></body></html>"""
        with tempfile.TemporaryDirectory() as tmp:
            structure = su.extract_source_units(
                html, path="fixture/demo.html", asset_root=Path(tmp),
            )
        self.assertEqual(structure["status"], "ok")
        by_code: dict[str, list[dict]] = {}
        for diag in structure["diagnostics"]:
            by_code.setdefault(diag["code"], []).append(diag)
            self.assertEqual(diag["locator"]["path"], "fixture/demo.html")
            self.assertGreater(diag["locator"]["line"], 0)
            self.assertGreater(diag["locator"]["column"], 0)
            self.assertGreater(diag["locator"]["element"], 0)
        missing = by_code["missing_image"]
        self.assertTrue(any(d["detail"] == "missing.png" and d.get("unit_id") for d in missing))
        self.assertTrue(any(d["detail"] == "figure_without_media" for d in missing))
        self.assertEqual(len(by_code["duplicate_anchor"]), 1)
        self.assertEqual(by_code["duplicate_anchor"][0]["anchor"], "dup")
        self.assertIsNotNone(by_code["duplicate_anchor"][0]["first_locator"])
        self.assertTrue(by_code["unknown_embed"])
        self.assertTrue(by_code["dynamic_resource"])
        # Duplicate anchors still produce distinct structural paths.
        paths = [u["structure_path"] for u in structure["units"]]
        self.assertEqual(len(paths), len(set(paths)))
        figures = [u for u in structure["units"] if u["kind"] == "figure"]
        self.assertTrue(all(u["role"] == "resource" and u["visibility"] == "unavailable" for u in figures))
        resources = [u for u in structure["units"] if u["kind"] == "resource"]
        self.assertEqual({u["variant"] for u in resources}, {"iframe", "canvas"})

    def test_generic_example_templates_and_aria_labels_are_preserved(self) -> None:
        html = """<!doctype html><html><body><main><section id="demo">
<article class="card calc-card" id="example-1">
  <span class="pill hl calculation-title"><span class="red-mark">Example 1 · Test</span></span>
  <h3>Worked title</h3><p>Stem text.</p>
  <details class="solution"><summary>Show</summary><div class="details-body"><p>Answer text.</p></div></details>
  <div class="quiz-inline"><h4>Your turn</h4><p>Try this.</p>
    <details class="solution"><summary>Reveal</summary><div class="details-body"><p>Answer two.</p></div></details>
  </div>
</article>
<svg role="img" aria-label="Standalone diagram label"><path d="M0 0"/></svg>
<figure aria-label="Video alternative explanation"><video src="x.mp4"></video><figcaption>Loop caption</figcaption></figure>
</section></main></body></html>"""
        structure = su.extract_source_units(html, path="fixture/generic.html")
        by_kind: dict[str, list[dict]] = {}
        for unit in structure["units"]:
            by_kind.setdefault(unit["kind"], []).append(unit)
        example = by_kind["example"][0]
        self.assertEqual(example["content"]["label"], "Example 1 · Test")
        self.assertEqual(example["content"]["number"], 1)
        self.assertEqual(example["content"]["title"], "Worked title")
        self.assertNotIn("Answer text", example["text"])
        solutions = by_kind["solution"]
        self.assertEqual(len(solutions), 2)
        self.assertTrue(all(s["visibility"] == "teacher" for s in solutions))
        nested_quiz = by_kind["question"][0]
        self.assertEqual(nested_quiz["visibility"], "student")
        self.assertEqual(nested_quiz["parent"], example["unit_id"])
        self.assertNotIn("Answer two", nested_quiz["text"])
        figures = by_kind["figure"]
        standalone = next(f for f in figures if f["content"]["available"] and "Standalone" in f["text"])
        self.assertEqual(standalone["content"]["aria_label"], "Standalone diagram label")
        self.assertEqual(standalone["content"]["alt"], "Standalone diagram label")
        video_figure = next(f for f in figures if not f["content"]["available"])
        self.assertEqual(video_figure["content"]["aria_label"], "Video alternative explanation")
        self.assertEqual(video_figure["visibility"], "unavailable")
        self.assertTrue(any(
            d["code"] == "unknown_embed" and d["unit_id"] == video_figure["unit_id"]
            for d in structure["diagnostics"]
        ))

    def test_missing_source_and_digest_mismatch_degrade_explicitly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            missing = su.read_source_structure(Path(tmp) / "absent.html", root=tmp)
        self.assertEqual(missing["status"], "degraded")
        self.assertEqual(missing["reason"], "source_missing")
        self.assertEqual(missing["units"], [])
        self.assertEqual(missing["diagnostics"][0]["code"], "source_missing")
        self.assertTrue(missing["diagnostics"][0]["locator"]["path"].endswith("absent.html"))
        mismatch = su.read_source_structure(
            PHYSICS_SRC, root=ROOT, expected_sha256="0" * 64,
        )
        self.assertEqual(mismatch["status"], "degraded")
        self.assertEqual(mismatch["reason"], "source_digest_mismatch")
        self.assertEqual(mismatch["units"], [])
        self.assertEqual(mismatch["diagnostics"][0]["code"], "source_digest_mismatch")
        self.assertEqual(mismatch["diagnostics"][0]["expected_sha256"], "0" * 64)
        alignment = su.align_legacy(
            mismatch,
            {"blocks": [{"id": "old-1", "target": PHYSICS_TARGET, "kind": 2, "text": "flat text"}]},
            target=PHYSICS_TARGET,
        )
        self.assertEqual(alignment["status"], "degraded")
        self.assertEqual(alignment["mapping"], [])
        self.assertEqual([d["code"] for d in alignment["diagnostics"]], ["source_digest_mismatch"])

    def test_unstructured_old_block_diagnostics_are_locatable(self) -> None:
        structure = _structure(PHYSICS_SRC)
        legacy = {
            "blocks": [
                {"id": "legacy-empty", "target": PHYSICS_TARGET, "kind": 2, "text": "   "},
                {"id": "legacy-unknown", "target": PHYSICS_TARGET, "kind": 2, "text": "Unrelated legacy prose."},
                {
                    "id": "legacy-flat",
                    "target": "heat",
                    "kind": "teaching",
                    "text": "An electric field moves free electrons through a metal. Collisions transfer energy to the metal lattice."
                    "The lattice vibrates more as its temperature increases. Heaters, cookers, hairdryers, and kettles use this heating effect.",
                },
            ]
        }
        alignment = su.align_legacy(structure, legacy)
        diags = [d for d in alignment["diagnostics"] if d["code"] == "unstructured_old_block"]
        by_id = {d["legacy_id"]: d for d in diags}
        self.assertEqual(by_id["legacy-empty"]["reason"], "empty")
        self.assertEqual(by_id["legacy-empty"]["locator"]["path"], "data/source/ch23.html")
        self.assertEqual(by_id["legacy-empty"]["locator"]["legacy_id"], "legacy-empty")
        self.assertEqual(by_id["legacy-unknown"]["reason"], "unmatched")
        self.assertEqual(by_id["legacy-unknown"]["locator"]["legacy_id"], "legacy-unknown")
        self.assertIn("legacy-flat", by_id)
        self.assertIn(by_id["legacy-flat"]["reason"], {"flattened", "partial"})
        self.assertTrue(by_id["legacy-flat"]["locator"].get("unit_id"))


class LegacyCompatibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.physics = _structure(PHYSICS_SRC)

    def test_old_lesson_struct_physics_experiment_alignment(self) -> None:
        lesson_struct = json.loads(LESSON_STRUCT.read_text(encoding="utf-8"))
        legacy = su.legacy_from_lesson_struct(lesson_struct, anchors=[PHYSICS_TARGET])
        alignment = su.align_legacy(self.physics, legacy, target=PHYSICS_TARGET)
        self.assertEqual(alignment["status"], "ok")
        self.assertEqual(len(alignment["mapping"]), 7)
        self.assertTrue(all(m["match"] == "exact" and m["coverage"] == 1.0 for m in alignment["mapping"]))
        by_id = {u["unit_id"]: u for u in self.physics["units"]}
        method_block = next(
            m for m in alignment["mapping"]
            if m["legacy"]["kind"] == "list" and len(m["units"]) == 1
            and by_id[m["units"][0]].get("variant") == "method"
        )
        method_unit = by_id[method_block["units"][0]]
        self.assertEqual(method_unit["content"]["item_count"], 6)
        # The legacy lesson_struct path omitted the experiment figure; the gap is locatable.
        experiment = next(
            u for u in self.physics["units"]
            if u["kind"] == "experiment" and u["target"] == PHYSICS_TARGET
        )
        experiment_figure = next(
            c for c in _children(self.physics, experiment) if c["kind"] == "figure"
        )
        omitted = [
            d for d in alignment["diagnostics"]
            if d["code"] == "source_unit_not_imported"
        ]
        self.assertIn(experiment_figure["unit_id"], {d["unit_id"] for d in omitted})
        self.assertTrue(all(d["locator"]["line"] > 0 for d in omitted))
        self.assertEqual({by_id[d["unit_id"]]["kind"] for d in omitted}, {"figure"})

    def test_flat_export_maths_compound_alignment_uses_fixture_units(self) -> None:
        structure = json.loads((FIXTURES / "minimal_maths_compound.units.json").read_text())
        by_id = {u["unit_id"]: u for u in structure["units"]}
        list_unit = next(
            u for u in structure["units"]
            if u["kind"] == "list" and u["target"] == MATHS_TARGET
        )
        items = [by_id[cid] for cid in list_unit["children"]]
        glued = "".join(su.normalize_alignment_text(item["text"]) for item in items)
        flat_block = {
            "id": "fixture:key_points", "target": MATHS_TARGET, "kind": "key_points",
            "text": glued,
        }
        equations = []
        for index, unit in enumerate(
            [u for u in structure["units"] if u["kind"] == "equation"], start=1
        ):
            # Legacy export flattened <sup> markers while keeping the exponent glyph.
            equations.append({
                "id": f"fixture:e{index}",
                "target": MATHS_TARGET,
                "kind": "equation",
                "text": unit["text"].replace("^{", "").replace("}", ""),
            })
        alignment = su.align_legacy(
            structure, {"blocks": [flat_block], "equations": equations}, target=MATHS_TARGET,
        )
        self.assertEqual(alignment["mapping"][0]["match"], "exact")
        self.assertEqual(alignment["mapping"][0]["units"], [list_unit["unit_id"]])
        diag_codes = [d["code"] for d in alignment["diagnostics"]]
        self.assertIn("unstructured_old_block", diag_codes)
        self.assertIn("legacy_lost_markup", diag_codes)
        flat_diag = next(d for d in alignment["diagnostics"] if d["code"] == "unstructured_old_block")
        self.assertEqual(flat_diag["reason"], "flat_export")
        self.assertEqual(flat_diag["locator"]["unit_id"], list_unit["unit_id"])
        lost_details = {d["detail"] for d in alignment["diagnostics"] if d["code"] == "legacy_lost_markup"}
        self.assertIn("^{n}", lost_details)
        self.assertIn("^{2}", lost_details)
        self.assertIn("^{3}", lost_details)
        self.assertTrue(all(m["match"] == "exact" for m in alignment["mapping"][1:]))
        self.assertTrue(all(d["code"] == "lost_markup" for d in alignment["differences"]))

    def test_old_seed_and_block_reader_still_work(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "ch23.sqlite"
            counts = seed_ch23(db)
            self.assertEqual(counts["lesson_block"], 59)
            self.assertEqual(counts["equation"], 7)
            self.assertEqual(counts["visual"], 4)
            store = open_store(db)
            try:
                kp_rows = store.conn.execute(
                    "SELECT id, anchor FROM knowledge_point ORDER BY ordinal"
                ).fetchall()
                anchors = {row["id"]: row["anchor"] for row in kp_rows}
                kp_id = next(kp for kp, anchor in anchors.items() if anchor == PHYSICS_TARGET)
                rows = store.repos.content.blocks(kp_id)
                self.assertEqual(len(rows), 7)
                legacy = su.legacy_from_db_rows(rows, kp_anchors=anchors)
                alignment = su.align_legacy(self.physics, legacy, target=PHYSICS_TARGET)
                self.assertTrue(all(m["match"] == "exact" for m in alignment["mapping"]))
                method = next(m for m in alignment["mapping"] if m["legacy"]["kind"] == 5)
                self.assertEqual(len(by_ids := {u["unit_id"]: u for u in self.physics["units"]}[method["units"][0]]["children"]), 6)
                # Old payload readers are unaffected by the side-path structure schema.
                payload_rows = [
                    row for row in rows
                    if row["payload"]
                ]
                self.assertTrue(payload_rows)
                first_payload = json.loads(payload_rows[0]["payload"])
                self.assertIsInstance(first_payload, dict)
            finally:
                store.close()

    @unittest.skipUnless(BANK.exists(), "requires the local V3 review snapshot")
    def test_reviewed_export_alignment_for_physics_and_maths(self) -> None:
        with closing(sqlite3.connect(BANK)) as conn:
            physics_content = json.loads(conn.execute(
                "SELECT content FROM chapter WHERE id=?",
                ("ch23-heating-effect-of-an-electric-current",),
            ).fetchone()[0])
            maths_content = json.loads(conn.execute(
                "SELECT content FROM chapter WHERE id=?",
                ("didnt-check-maths-7-financial-maths",),
            ).fetchone()[0])
        maths = _structure(MATHS_SRC)
        physics_align = su.align_legacy(
            self.physics, su.legacy_from_review_content(physics_content),
        )
        heat_mapping = next(
            m for m in physics_align["mapping"]
            if m["legacy"]["collection"] == "blocks" and m["legacy"]["target"] == "heat"
        )
        self.assertEqual(heat_mapping["match"], "flattened")
        self.assertGreaterEqual(len(heat_mapping["units"]), 5)
        self.assertEqual(heat_mapping["coverage"], 1.0)
        self.assertTrue(any(
            d["code"] == "unstructured_old_block" and d.get("target") == "heat"
            for d in physics_align["diagnostics"]
        ))
        maths_align = su.align_legacy(
            maths, su.legacy_from_review_content(maths_content), target=MATHS_TARGET,
        )
        block_mapping = next(
            m for m in maths_align["mapping"] if m["legacy"]["collection"] == "blocks"
        )
        self.assertEqual(block_mapping["match"], "exact")
        equation_mappings = [
            m for m in maths_align["mapping"] if m["legacy"]["collection"] == "equations"
        ]
        self.assertEqual(len(equation_mappings), 4)
        self.assertTrue(all(m["match"] == "exact" for m in equation_mappings))
        lost = {
            d["detail"] for d in maths_align["diagnostics"]
            if d["code"] == "legacy_lost_markup"
        }
        self.assertTrue({"^{n}", "^{2}", "^{3}", "^{5}"} <= lost)
        self.assertTrue(any(
            d["code"] == "unstructured_old_block" and d.get("reason") == "flat_export"
            for d in maths_align["diagnostics"]
        ))


if __name__ == "__main__":
    unittest.main()
