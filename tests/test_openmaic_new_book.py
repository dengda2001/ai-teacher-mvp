import hashlib
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import openmaic_new_book as book

PATH = "chapter.html"
BASELINE = sorted(book.PREVIEW)[0]
HTML = """<main><section id="heat">
<article class="experiment">Compare.</article>
<article class="worked">Example</article>
<article class="quiz-card">What is <math><mi>x</mi></math>?
<svg viewBox="0 0 10 10"><path d="M0 0"/></svg>
<details class="solution">First answer</details></article>
</section></main>"""


class NewBookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / PATH
        self.file.write_text(HTML)
        preview = self.root / BASELINE
        preview.parent.mkdir(parents=True)
        preview.write_text(HTML)
        self.store = book.NewBook(self.root / "book.sqlite", self.root)
        manifest = patch.object(book, "MANIFEST", (PATH, BASELINE))
        manifest.start()
        self.addCleanup(manifest.stop)

    def first(self):
        return self.store.sync()["files"][0]

    def release(self):
        revision = self.first()["revision"]
        self.store.approve(revision, "teacher")
        self.store.publish(revision)
        return revision

    def test_manifest(self):
        with patch.object(book, "MANIFEST", ORIGINAL):
            self.assertEqual(len(set(book.MANIFEST)), 49)
            self.assertEqual(len(book.PREVIEW), 19)
            self.assertEqual(book.PREVIEW, {p for p in book.MANIFEST if p.startswith("didnt check/")})

    def test_exact_spans_and_redacted_report(self):
        report = self.store.sync()
        self.assertNotIn("First answer", str(report))
        self.assertNotIn(str(self.root), str(report))
        self.assertEqual(report["files"][0]["counts"], dict.fromkeys(book.KINDS, 1))
        self.assertEqual(report["hits"], 0)
        self.assertEqual(self.store.sync()["hits"], 2)
        self.release()
        source = self.store.approved(PATH)
        by_kind = {i["kind"]: i for i in source["items"]}
        for i in source["items"]:
            self.assertEqual(i["sha256"], hashlib.sha256(HTML.encode()).hexdigest())
            self.assertEqual(i["path"], PATH)
            self.assertEqual(i["target"], "heat")
            raw = source["html"][i["start"]:i["end"]]
            self.assertEqual(hashlib.sha256(raw.encode()).hexdigest(), i["content_sha256"])
        for kind, raw in (("image", '<svg viewBox="0 0 10 10"><path d="M0 0"/></svg>'),
                          ("formula", "<math><mi>x</mi></math>"),
                          ("solution", '<details class="solution">First answer</details>')):
            item = by_kind[kind]
            self.assertEqual(HTML[item["start"]:item["end"]], raw)
            self.assertEqual(item["parent"], by_kind["practice"]["anchor"])

    def test_zoom_placeholder_and_nested_wording_are_not_source_items(self):
        raw = HTML.replace("What is", '<div class="source-wording">What is') + '<dialog><img alt=""></dialog>'
        items, audit = book.parse_source(PATH, raw)
        self.assertFalse(audit["blockers"])
        self.assertEqual(audit["counts"]["image"], 1)
        self.assertEqual(audit["counts"]["practice"], 1)
        self.assertEqual(items[-1]["kind"], "solution")

    def test_standalone_answers_and_teacher_notes(self):
        raw = ('<main><section><p class="answer"><math>x</math></p></section></main>'
               '<details class="teacher-note">Private</details>')
        items, audit = book.parse_source(PATH, raw)
        self.assertEqual(audit["counts"]["solution"], 1)
        self.assertTrue(items[-1]["teacher_only"])
        note, = audit["teacher_notes"]
        self.assertEqual(raw[note["start"]:note["end"]], '<details class="teacher-note">Private</details>')

    def test_new_sources_are_discovered_and_deletions_remain_visible(self):
        self.store.sync()
        added = self.root / "new.HTML"
        added.write_text(HTML)
        unchecked = self.root / "didnt check" / "extra.html"
        unchecked.write_text(HTML)
        report = self.store.sync()
        self.assertEqual((report["total"], report["hits"], report["preview_only"]), (4, 2, 2))
        _, _, preview, normal = report["files"]
        self.assertFalse(preview["baseline"])
        self.assertTrue(preview["preview_only"])
        with self.assertRaisesRegex(ValueError, "preview_only"):
            self.store.approve(preview["revision"], "teacher")
        self.store.approve(normal["revision"], "teacher")
        added.unlink()
        missing = self.store.sync()["files"][-1]
        self.assertEqual(missing["blockers"], ["missing_source"])
        with self.assertRaisesRegex(ValueError, "missing_source"):
            self.store.publish(normal["revision"])
        self.assertEqual(self.store.approved("new.HTML")["html"], HTML)

    def test_review_and_preview(self):
        first, second = self.store.sync()["files"]
        self.assertNotEqual(first["revision"], second["revision"])
        self.assertTrue(second["preview_only"])
        with self.assertRaisesRegex(ValueError, "teacher_review"):
            self.store.publish(first["revision"])
        with self.assertRaisesRegex(ValueError, "teacher_review"):
            self.store.approve(first["revision"], " ")
        with self.assertRaisesRegex(ValueError, "preview_only"):
            self.store.approve(second["revision"], "teacher")
        with self.assertRaisesRegex(ValueError, "preview_only"):
            self.store.publish(second["revision"])
        with self.assertRaisesRegex(ValueError, "teacher_review"):
            self.store.approved(BASELINE)

    def test_incremental_immutable(self):
        old = self.release()
        self.file.write_text(HTML.replace("First", "Second"))
        report = self.store.sync()
        self.assertEqual(report["hits"], 1)
        new = report["files"][0]["revision"]
        self.assertNotEqual(old, new)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.store.publish(old)
        self.store.approve(new, "reviewer")
        self.assertIn("Second", self.store.approved(PATH)["html"])
        self.assertEqual(HTML, self.store.approved(PATH, published=True)["html"])
        with patch.object(book, "VERSION", "next"):
            self.assertNotEqual(new, self.first()["revision"])
            with self.assertRaisesRegex(ValueError, "stale"):
                self.store.publish(new)
        self.store.publish(new)
        self.assertEqual(new, self.store.approved(PATH, published=True)["revision"])

    def test_release_blockers_preserve_live(self):
        old = self.release()
        for extra, error in (('<div id="heat"></div>', "duplicate_id"),
                             ('<a href="#absent">ref</a>', "broken_ref"),
                             ('<img src="missing.png">', "unbound_image"),
                             ('<article class="worked">more</article>', "approved_count_drift")):
            with self.subTest(error=error):
                self.file.write_text(HTML.replace("</main>", extra + "</main>"))
                entry = self.first()
                self.assertIn(error, str(entry["blockers"]))
                with self.assertRaisesRegex(ValueError, "blocked"):
                    self.store.approve(entry["revision"], "teacher")
                self.assertEqual(old, self.store.approved(PATH)["revision"])
                self.assertEqual(old, self.store.approved(PATH, published=True)["revision"])
        self.file.unlink()
        self.assertEqual(self.first()["blockers"], ["missing_source"])
        with self.assertRaisesRegex(ValueError, "missing_source"):
            self.store.publish(old)
        self.assertEqual(HTML, self.store.approved(PATH)["html"])

    def test_anonymous_sibling_reordering(self):
        a, b = '<div class="equation">A</div>', '<div class="equation">B</div>'
        self.file.write_text(HTML.replace("</main>", a + b + "</main>"))
        self.release()
        self.file.write_text(HTML.replace("</main>", b + a + "</main>"))
        self.assertIn("approved_order_drift:formula", self.first()["blockers"])

    def test_lost_or_reordered_extraction(self):
        original = book._extract
        with patch.object(book, "_extract", side_effect=lambda *args: original(*args)[:-1]):
            items, report = book.parse_source(PATH, HTML)
            self.assertEqual(report["diffs"]["solution"], -1)
            self.assertEqual(len(report["omissions"]["solution"]), 1)
            self.assertIn("count_drift", report["blockers"])
        with patch.object(book, "_extract", side_effect=lambda *args: original(*args)[::-1]):
            _, report = book.parse_source(PATH, HTML)
            self.assertIn("order_or_anchor_drift", report["blockers"])

    def test_corrupt_preview_cannot_replace_live(self):
        old = self.release()
        self.file.write_text(HTML.replace("First", "Second"))
        new = self.first()["revision"]
        conn = sqlite3.connect(self.store.db)
        self.addCleanup(conn.close)
        with conn:
            conn.execute("UPDATE sources SET items='[]' WHERE revision=?", (new,))
        with self.assertRaisesRegex(ValueError, "corrupt"):
            self.store.approve(new, "teacher")
        self.assertEqual(old, self.store.approved(PATH, published=True)["revision"])


ORIGINAL = book.MANIFEST
