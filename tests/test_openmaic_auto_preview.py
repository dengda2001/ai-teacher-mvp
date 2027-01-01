from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app import openmaic_auto_author as author
from app.openmaic_auto_review import AutoReview
from scripts.openmaic_auto_preview import compile_candidate
from scripts.openmaic_local import prepare
from tests.test_openmaic_svg import physics


class AutoPreviewTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        _, self.spec, self.context = physics()
        self.version = author._version(self.context, self.spec)

    def review(self):
        return AutoReview(self.directory, self.context, self.spec, self.version)

    def test_review_pin_checksum_and_renderer_change(self):
        review = self.review()
        self.assertEqual(review.status(), "pending")
        self.assertEqual(self.review().revision, review.revision)
        with self.assertRaises(ValueError):
            review.decide("stale", "test", "approved")
        review.decide(review.revision, "test", "approved")
        self.assertEqual(self.review().status(), "approved")
        with patch("app.openmaic_auto_review.dependencies", return_value={"render": "changed"}):
            changed = self.review()
            self.assertNotEqual(review.revision, changed.revision)
            self.assertEqual(changed.status(), "pending")
        with sqlite3.connect(review.path) as db:
            db.execute("UPDATE guided_specs SET checksum='corrupt'")
        with self.assertRaisesRegex(ValueError, "spec_corrupt"):
            self.review()

    def test_rejection_final_and_rehearsal_opt_in(self):
        review = self.review()
        review.decide(review.revision, "test", "rejected")
        self.assertEqual(self.review().status(), "rejected")
        with self.assertRaises(ValueError):
            review.decide(review.revision, "test", "approved")
        with self.assertRaises(ValueError):
            prepare(self.directory / "room", candidates={})
        with self.assertRaisesRegex(ValueError, "isolated_rehearsal"):
            compile_candidate(self.directory, author.book.MANIFEST[0], "pulse")

    def test_compile_bound_image_and_script(self):
        page = "Maths/3. length_area_volume.html"
        evidence, data = author.source.extract(page, "circles")
        self.assertTrue(data)
        self.context.update(source_page=page, source_sha=evidence["sourceFingerprint"]["sha256"],
                            visual_source=evidence)
        self.context["kp"].update(target="circles", title="Test")
        self.spec["kp_id"] = "circles"
        report = dict(status="generated", review_status="pending", version=author._version(self.context, self.spec))
        with patch.object(author, "load_verified", return_value=(self.context, self.spec, report)):
            plan = compile_candidate(self.directory, page, "circles", rehearsal=True)
            self.assertIn('id="original"', plan["scene"]["content"]["html"])
            self.assertEqual(plan["board"]["review"], "pending")
            self.assertFalse(plan["board"]["publishable"])
            self.assertEqual([a["text"] for a in plan["scene"]["actions"][1::2]],
                             [u["text"] for u in self.context["teacher_script"]])
            with self.assertRaisesRegex(ValueError, "review_blocked"):
                compile_candidate(self.directory, page, "circles", approved_revision=plan["board"]["reviewRevision"])
            self.context["source_sha"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "source_drift"):
                compile_candidate(self.directory, page, "circles", rehearsal=True)
