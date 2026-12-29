import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import openmaic_new_book as book
from scripts import openmaic_pilot as pilot


PAGE = """<main><section id="topic"><h2>Length</h2><p>Compare two lengths.</p>
<p class="teacher-note">SECRET</p><article class="question">PRIVATE QUESTION
<details class="solution">SECRET SOLUTION</details></article></section>
<section id="review"><h2>Review</h2><canvas></canvas><input type="range"></section></main>"""
GUIDE = dict(question="What can you compare?", speech="Read both lengths.", highlight="excerpt")


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "maic15"
        path = "sample.html"
        (self.root / path).write_text(PAGE)
        self.db = self.root / "new-book.sqlite"
        with patch.object(book, "MANIFEST", (path,)):
            book.NewBook(self.db, self.root).sync()
        for mock in (
            patch.object(pilot, "COURSES", {"demo": ("Measures", path, book._sha(PAGE), 2)}),
            patch.object(pilot, "EXCERPTS", {"demo": {"topic": "Compare two lengths."}}),
            patch.object(pilot, "load_env_file"),
            patch.dict(os.environ, dict(LLM_MODEL=pilot.MODEL, LLM_API_KEY="sample-key",
                                        LLM_BASE_URL="https://example.invalid")),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    @patch.object(pilot.httpx, "post")
    def test_offline_preserves_source_and_reports_gaps(self, post):
        before = self.db.read_bytes()
        pilot.build("offline", self.root)
        post.assert_not_called()
        self.assertEqual(before, self.db.read_bytes())
        course, = json.loads((self.out / "offline.json").read_text())["courses"]
        self.assertEqual("preview", course["status"])
        self.assertEqual([1, 2, 3, 4], [p["scene"]["order"] for p in course["plans"]])
        self.assertNotIn("SECRET", json.dumps(course))
        self.assertEqual(["review"], course["report"]["local_only"])
        self.assertEqual({"range", "canvas"}, {i["tag"] for i in course["report"]["unsupported"]})

    @patch.object(pilot.httpx, "post")
    def test_only_selected_excerpt_sent_and_cache_resumes(self, post):
        post.return_value.json.return_value = dict(
            choices=[dict(finish_reason="stop", message=dict(content=json.dumps(GUIDE)))],
            model=pilot.MODEL, usage=dict(prompt_tokens=103, completion_tokens=46))
        pilot.build("generate", self.root)
        pilot.build("generate", self.root)
        post.assert_called_once()
        self.assertEqual("Measures\nCompare two lengths.", post.call_args.kwargs["json"]["messages"][1]["content"])
        course, = json.loads((self.out / "preview.json").read_text())["courses"]
        actions = course["plans"][1]["scene"]["actions"]
        self.assertEqual(GUIDE["question"], actions[0]["text"])
        self.assertEqual(course["cues"]["topic"], actions[1]["target"])
        self.assertEqual(GUIDE["speech"], actions[2]["text"])
        self.assertFalse(any("sample-key" in p.read_text() for p in self.out.rglob("*.json")))

    @patch.object(pilot.httpx, "post")
    def test_failed_generation_never_replaces_preview(self, post):
        self.out.mkdir()
        preview = self.out / "preview.json"
        preview.write_text("prior")
        with patch.dict(os.environ, {"LLM_API_KEY": ""}), self.assertRaisesRegex(ValueError, "configuration"):
            pilot.build("generate", self.root)
        with patch.object(pilot, "LIMIT", 0), self.assertRaisesRegex(ValueError, "budget"):
            pilot.build("generate", self.root)
        post.assert_not_called()
        post.side_effect = TimeoutError
        with self.assertRaisesRegex(pilot.Blocked, "TimeoutError"):
            pilot.build("generate", self.root)
        self.assertEqual("prior", preview.read_text())

    def test_rejects_bad_model_usage_or_markup(self):
        valid = dict(guide=GUIDE, model=pilot.MODEL, usage=[100, 40])
        for change in [dict(model="other"), dict(usage=[0, 10]), dict(usage=[100, 257]),
                       dict(guide=dict(GUIDE, speech="<script>")), dict(guide=dict(GUIDE, highlight="#private"))]:
            with self.assertRaises(ValueError):
                pilot.validate({**valid, **change})

    @patch.object(pilot.httpx, "post")
    def test_invalid_response_is_metered_and_retry_shares_cache(self, post):
        body = dict(choices=[dict(finish_reason="stop", message=dict(content="{}"))],
                    model=pilot.MODEL, usage=dict(prompt_tokens=140, completion_tokens=25))
        post.return_value.json.return_value = body
        with self.assertRaisesRegex(pilot.Blocked, "guide_fields"):
            pilot.build("generate", self.root)
        record, = (self.out / "attempts").glob("*.json")
        self.assertEqual(pilot.estimate(140, 25), json.loads(record.read_text())["peak_cny"])
        body["choices"][0]["message"]["content"] = json.dumps(GUIDE)
        pilot.build("generate", self.root, selected="demo")
        pilot.build("generate", self.root)
        self.assertEqual(2, post.call_count)
        report = json.loads((self.out / "preview-report.json").read_text())
        self.assertEqual(1, report["failed_or_reserved"])
        self.assertEqual(2 * pilot.estimate(140, 25), report["cumulative_peak_cny"])
