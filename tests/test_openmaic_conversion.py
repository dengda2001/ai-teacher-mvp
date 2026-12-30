import base64
import copy
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app import openmaic_conversion as conversion
from app import openmaic_new_book as source
from app.openmaic_conversion import Lessons, PILOTS

PAGE = """<main><section id="pressure"><h2>Pressure</h2><p>Area matters.</p>
<div class="teacher-note">SECRET NOTE<img src="data:image/png;base64,YQ=="></div>
<div class="quiz-card"><p data-answer="SECRET VALUE">Compare.</p>
<details class="solution"><p>SECRET KEY</p></details><span class="hint">SECRET HINT</span>
<aside class="explanation">SECRET EXPLANATION</aside><script>SECRET SCRIPT</script>
<input value="SECRET INPUT"><p hidden>SECRET HIDDEN</p></div>
<svg viewBox="0 0 20 20"><circle r="1"/></svg></section>
<section id="more"><h2>More</h2><canvas></canvas></section></main>"""
PATH = "unit.html"
PREVIEW = "didnt check/unit.html"


class LessonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / PATH).write_text(PAGE)
        (root / PREVIEW).parent.mkdir()
        (root / PREVIEW).write_text(PAGE)
        manifest = patch.object(source, "MANIFEST", (PATH, PREVIEW))
        manifest.start()
        self.addCleanup(manifest.stop)
        self.book = source.NewBook(root / "test.sqlite", root)
        self.lessons = Lessons(self.book)
        self.revision = self.book.sync()["files"][0]["revision"]

    def draft(self, **kwargs):
        return self.lessons.draft(PATH, "pressure", **kwargs)

    def test_source_gate_and_isolation(self):
        for path in (PATH, PREVIEW):
            with self.assertRaises(ValueError):
                self.lessons.draft(path, "pressure")
        self.book.approve(self.revision, "teacher")
        draft = self.draft()
        self.assertEqual(self.draft(), draft)
        self.assertNotIn("SECRET", json.dumps(draft))
        intro, reading = draft["plans"]
        self.assertEqual([a["type"] for a in intro["scene"]["actions"]],
                         ["spotlight", "speech", "laser", "speech"])
        self.assertIn("Compare.", reading["scene"]["content"]["html"])
        self.assertEqual(len(reading["assets"]), 1)
        encoded = reading["scene"]["content"]["html"].split("base64,")[1].split('"')[0]
        self.assertIn(b'<circle r="1"/>', base64.b64decode(encoded))
        report = self.lessons.chapter(PATH)
        self.assertEqual([draft], report["drafts"])
        self.assertIn("redraw_required", report["blocked"][0]["reason"])
        self.assertTrue(report["unmapped"])
        with self.assertRaises(ValueError):
            self.lessons.approved(PATH, "pressure")

    def test_bounded_speech_and_redraw(self):
        self.book.approve(self.revision, "teacher")
        draft = self.draft(suggestions=[dict(effect="laser", quote="Pressure")])
        for cue in [dict(effect="laser", quote="Made up"), dict(effect="laser", quote="Pressure", html="..."),
                    dict(effect="script", quote="Pressure"), dict(effect="speech", quote="SECRET NOTE")]:
            with self.assertRaises(ValueError):
                self.draft(suggestions=[cue])
        asset, = draft["plans"][-1]["assets"]
        redraw = dict(original=asset["original"], reviewer="", reason="contrast",
                      src="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        with self.assertRaises(ValueError):
            self.draft(redraws={asset["anchor"]: redraw})
        redraw["reviewer"] = "teacher"
        updated = self.draft(redraws={asset["anchor"]: redraw})
        self.assertTrue(updated["plans"][-1]["assets"][0]["redrawn"])
        redraw["original"] = "other"
        with self.assertRaises(ValueError):
            self.draft(redraws={asset["anchor"]: redraw})

    def test_review_recomputes_and_falls_back(self):
        self.book.approve(self.revision, "teacher")
        first = self.draft()
        old = self.lessons.approve(first, "teacher")
        candidate = self.draft()
        self.assertEqual(candidate["fallback_revision"], old)
        for key, value in [("anchors", []), ("assets", []), ("source_order", 100), ("scene", {})]:
            bad = copy.deepcopy(candidate)
            bad["plans"][-1][key] = value
            with self.assertRaises(ValueError):
                self.lessons.approve(bad, "teacher")
        self.assertEqual(first, self.lessons.approved(PATH, "pressure"))
        new = self.lessons.approve(candidate, "teacher")
        self.assertEqual(new, self.lessons.approved(PATH, "pressure")["revision"])
        with closing(sqlite3.connect(self.book.db)) as conn, conn:
            candidate["plans"][0]["scene"]["actions"][1]["text"] = "Incorrect."
            payload = source._json(candidate)
            checksum = source._sha(source._json([new, PATH, "pressure", payload, "teacher"]))
            conn.execute("UPDATE lesson_reviews SET payload=?,checksum=? WHERE revision=?",
                         (payload, checksum, new))
        self.assertEqual(first, self.lessons.approved(PATH, "pressure"))

    def test_pilots_keep_original_content_and_widgets(self):
        with patch.object(source, "MANIFEST", tuple(path for path, _ in PILOTS)):
            for path, target in PILOTS:
                file = self.book.root / path
                file.parent.mkdir(exist_ok=True)
                file.write_bytes((source.ROOT / path).read_bytes())
            entries = {f["path"]: f for f in self.book.sync()["files"]}
            for path, target in PILOTS:
                self.book.approve(entries[path]["revision"], "local")
                plans = self.lessons.draft(path, target)["plans"]
                self.assertEqual(["intro", "simulation", "reading"], [p["role"] for p in plans])
                self.assertEqual([1, 2, 3], [p["scene"]["order"] for p in plans])
                self.assertIn("slider", plans[1]["scene"]["content"]["html"])
                html = plans[-1]["scene"]["content"]["html"]
                if target == "circles":
                    self.assertIn("updateSector()", html)
                    self.assertIn("degRadSlider", html)
                    self.assertIn("data:image/svg+xml;base64", html)
                    self.assertNotIn("3.26", html)
                else:
                    self.assertIn("Collisions transfer energy", html)
                    self.assertNotIn("worked-answer", html)

    def test_non_pilot_walkthrough_binds_safe_paragraphs_in_source_order(self):
        self.book.approve(self.revision, "teacher")
        draft = self.draft()
        narration = draft["narration"]
        self.assertEqual([n["quote"] for n in narration], ["Pressure", "Area matters.", "Compare."])
        scene = draft["plans"][-1]["scene"]
        for cue, focus, speech in zip(narration, scene["actions"][1::2], scene["actions"][2::2], strict=True):
            self.assertEqual(cue["target"], focus["target"])
            self.assertEqual(cue["quote"], speech["text"])
            self.assertIn('id="' + cue["target"][1:] + '"', scene["content"]["html"])
        self.assertEqual(["script", "input"], [d["tag"] for d in draft["unsupported_interactions"]])

    def test_split_practice_moves_worked_and_practice_blocks_to_own_scene(self):
        page = (
            '<main><section id="pressure">'
            '<div class="card teaching"><h2>Pressure</h2><p>Area matters.</p></div>'
            '<article class="card worked"><div class="worked-label">Worked example 1</div>'
            '<h3>A force on an area</h3><p>Find the pressure for 20 N on 2 m2.</p>'
            '<div class="worked-answer"><p>SECRET ANSWER</p></div></article>'
            '<div class="practice-pair"><p>Try these questions.</p><div>'
            '<article class="card quiz-card"><p>A force of 10 N acts on 5 m2. Find the pressure.</p>'
            '<details class="solution"><p>SECRET SOLUTION</p></details></article>'
            '</div></div></section></main>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / PATH).write_text(page)
            with patch.object(source, "MANIFEST", (PATH,)):
                book = source.NewBook(root / "split.sqlite", root)
                revision = book.sync()["files"][0]["revision"]
                book.approve(revision, "teacher")
                approved = book.approved(PATH)
            draft = conversion._compile(
                approved, "pressure", None, {}, None, conversion._verified_nodes(approved),
                split_practice=True,
            )
        self.assertEqual(["intro", "reading", "practice"], [plan["role"] for plan in draft["plans"]])
        reading, practice = draft["plans"][-2:]
        reading_html = reading["scene"]["content"]["html"]
        practice_html = practice["scene"]["content"]["html"]
        self.assertIn("Area matters.", reading_html)
        self.assertNotIn("worked example", reading_html.lower())
        self.assertNotIn("10 N", reading_html)
        self.assertIn("A force on an area", practice_html)
        self.assertIn("10 N", practice_html)
        self.assertNotIn("SECRET", practice_html)
        self.assertEqual([n["quote"] for n in draft["narrations"]["practice"]],
                         ["Worked example 1", "A force on an area", "Find the pressure for 20 N on 2 m2.",
                          "Try these questions.", "A force of 10 N acts on 5 m2. Find the pressure."])
        self.assertNotIn("SECRET", json.dumps(draft))

    def test_print_preference_never_overrides_private_ancestors(self):
        for classes in ("print-no-answers", "print-no-answers answer-panel", "teacher-only print-no-answers"):
            with self.subTest(classes=classes):
                (self.book.root / PATH).write_text(f'<body class="{classes}">{PAGE}</body>')
                revision = self.book.sync()["files"][0]["revision"]
                self.book.approve(revision, "teacher")
                if classes == "print-no-answers":
                    draft = self.draft()
                    self.assertIn("Area matters.", json.dumps(draft))
                    self.assertNotIn("SECRET", json.dumps(draft))
                else:
                    with self.assertRaisesRegex(ValueError, "private_anchor"):
                        self.draft()
