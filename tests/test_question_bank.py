"""Offline import checks with synthetic material only."""
import base64
import json
import re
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

    def test_media_inventory_keeps_script_dependencies_out_of_review_page(self):
        source = self.books / "ch1_a.html"
        text = source.read_text() + """
        <img src="absent.png"><svg viewBox="0 0 10 10"></svg>
        <canvas data-render="demo"></canvas><video src="absent.mov"></video>
        <script>window.shouldNeverRun = true</script>"""
        source.write_text(text)
        broken = self.root / "graph.svg"
        broken.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewbox="0 0 10 10"/>')
        self.rows[0]["visuals"] = [dict(id="a", kind="svg", path=broken.name)]
        self.rows[0]["scripts"] = [dict(path="absent.js")]
        report = self.run_import("media")
        chapter = report["chapters"][0]
        audit = chapter["media_audit"]
        self.assertEqual(audit["source"], dict(img=1, svg=1, video=1, canvas=1))
        self.assertEqual(audit["exported"]["canvas"], 0)
        for code in ("invalid_svg", "missing_assets", "media_count_mismatch",
                     "check_animation", "check_video"):
            self.assertIn(code, chapter["flags"])
        page = (self.root / "media/chapter-1.html").read_text()
        self.assertIn("graph.svg", page)
        self.assertIn("viewBox", page)
        self.assertIn("absent.js", page)
        self.assertIn("canvas L", page)
        self.assertIn(source.resolve().as_uri(), page)
        self.assertIn('target="_blank" rel="noopener noreferrer"', page)
        self.assertIn("在原教材中查看图表和动画", page)
        self.assertNotIn("<script", page)
        self.assertNotIn("shouldNeverRun", page)
        self.assertNotIn("<iframe", page)
        self.assertIn("chapter-1.html#media", (self.root / "media/issues.html").read_text())
        self.assertEqual(source.read_text(), text)

    def test_embedded_graph_counts_and_standalone_xml_case(self):
        from app.bank_media import audit_media
        html = '<svg></svg><svg></svg>'
        (self.root / "bundle.html").write_text(html)
        row = {"visuals": [{"kind": "svg", "path": "bundle.html"}]}
        report = audit_media(self.books, self.books / "ch1_a.html", html, self.root, row)
        self.assertEqual(report["source"], report["exported"])
        self.assertEqual(report["issues"], {})
        row["visuals"][0]["path"] = "graph.svg"
        graph = self.root / "graph.svg"
        xml = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
               '<pattern patternunits="userSpaceOnUse"/></svg>')
        graph.write_text(xml)
        report = audit_media(self.books, self.books / "ch1_a.html", "<svg/>", self.root, row)
        self.assertIn("patternUnits", report["issues"]["invalid_svg"][0])
        graph.write_text(xml.replace("patternunits", "patternUnits"))
        report = audit_media(self.books, self.books / "ch1_a.html", "<svg/>", self.root, row)
        self.assertEqual(report["issues"], {})

    def test_local_preview_preserves_original_case_and_skips_active_content(self):
        source = self.books / "ch1_a.html"
        source.write_text(source.read_text() + """
        <svg viewBox="0 0 100 50">
          <defs><pattern id="grid" patternUnits="userSpaceOnUse" width="5" height="5"/></defs>
          <rect width="10" height="5" fill="url(#grid)"/>
        </svg>
        <svg viewBox="0 0 2 2"><script>neverRun()</script><circle r="1"/></svg>
        <svg viewBox="0 0 2 2"><circle onload="neverRun()" r="1"/></svg>
        <svg viewBox="0 0 2 2"><animate attributeName="x"/><circle r="1"/></svg>
        <svg viewBox="0 0 2 2"><use href="file:///outside.svg#part"/></svg>
        <svg viewBox="0 0 2 2" id="animated"><circle r="1"/></svg>
        <svg><circle r="1"/></svg>
        <svg viewBox="0 0 4 4"><text x="1">hello</text></svg>
        <script>document.getElementById("animated")</script>""")
        audit = self.run_import("gallery")["chapters"][0]["media_audit"]
        self.assertEqual(audit["static_previews"], 2)
        self.assertEqual(audit["original_only"], 6)
        page = (self.root / "gallery/chapter-1.html").read_text()
        imgs = re.findall(r'src="data:image/svg\+xml;base64,([^"]+)"', page)
        first, last = [base64.b64decode(data).decode() for data in imgs]
        self.assertIn('xmlns="http://www.w3.org/2000/svg"', first)
        self.assertIn('viewBox="0 0 100 50"', first)
        self.assertIn('patternUnits="userSpaceOnUse"', first)
        self.assertIn("hello", last)
        self.assertNotIn("<svg", page)
        self.assertNotIn("neverRun", page)
        self.assertNotIn("data:image/svg", (self.root / "gallery/manifest.json").read_text())
        self.assertIn('loading="lazy"', page)
        self.assertIn("需原页核对", page)

    def test_inline_svg_repairs_html_case_only_before_static_preview(self):
        from app.bank_media import static_svg, svg_problem
        raw = """<svg xmlns="http://www.w3.org/2000/svg" viewbox="0 0 10 10"
                   preserveaspectratio="xMidYMid meet"><defs>
                   <lineargradient id="g" gradientunits="userSpaceOnUse"/>
                   <marker markerwidth="5" refx="2"/>
                   <pattern patternunits="userSpaceOnUse"/>
                   </defs><rect width="10" height="10" fill="url(#g)"/></svg>"""
        self.assertIn("viewBox", svg_problem(raw))
        preview = base64.b64decode(static_svg(raw, "").split(",", 1)[1]).decode()
        for name in ("viewBox", "preserveAspectRatio", "linearGradient", "gradientUnits",
                     "markerWidth", "refX", "patternUnits"):
            self.assertIn(name, preview)
        self.assertEqual(svg_problem(preview), "")
        self.assertIsNone(static_svg(raw.replace("<rect", '<rect onload="run()"'), ""))
        self.assertIsNone(static_svg(raw.replace("0 0 10 10", "0 0 0 10"), ""))

    def test_dialog_placeholder_is_not_a_missing_static_image(self):
        from app.bank_media import audit_media
        html = '<dialog><img id="zoomImage"></dialog><p>getElementById &lt;svg&gt;</p>'
        report = audit_media(self.books, self.books / "ch1_a.html", html, self.root, {})
        self.assertEqual(set(report["issues"]), {"dynamic_placeholder"})
        self.assertEqual(report["source"]["img"], 1)
        self.assertEqual(report["source"]["svg"], 0)

    def test_raster_preview_requires_supported_signature_and_size(self):
        from app.bank_media import IMAGE_LIMIT, raster_image
        prefix = "data:image/png;base64,"
        png = prefix + "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+a9p8AAAAASUVORK5CYII="
        self.assertEqual(raster_image(png), png)
        self.assertIsNone(raster_image(prefix + "PHN2Zz4="))
        self.assertIsNone(raster_image(png + "A" * (2 * IMAGE_LIMIT)))
        self.assertIsNone(raster_image("data:text/html;base64,PHN2Zz4="))

    def test_reject_source_symlink_outside_books(self):
        outside = self.root / "external.html"
        outside.write_text("not a textbook")
        (self.books / "escape.html").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "escapes textbook root"):
            self.run_import("escaped")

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
