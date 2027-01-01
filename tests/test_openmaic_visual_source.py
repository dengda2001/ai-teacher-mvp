from copy import deepcopy
import hashlib
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
import zlib

from app import openmaic_visual_source as source
from scripts.openmaic_pilot import COURSES


def course(page, digest, target):
    return dict(source=dict(path=page, sha256=digest), plans=[
        dict(role="intro", kp_id=target, scene=dict(stageId="stage_test", title="Test"))])


def png(pixel):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind+data)))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes([0, pixel]))) + chunk(b"IEND", b""))


class SourceTest(unittest.TestCase):
    def test_book(self):
        for name, target, kind in [("physics_heat", "filament", "rect"),
                                   ("maths_circles", "circles", "circle"),
                                   ("physics_heat", "heat", None)]:
            _, page, digest, _ = COURSES[name]
            original = course(page, digest, target)
            result = source.preview(original, target)
            self.assertEqual(result["status"], "preview" if kind else "no_image", result.get("errors"))
            source.visual._context(result["context"])
            self.assertTrue(result["context"]["needs_teacher_script"])
            self.assertNotEqual(result["context"]["teacher_script"][0]["text"],
                                result["context"]["source_quotes"][0]["text"])
            self.assertEqual(original, course(page, digest, target))
            if kind:
                evidence = result["evidence"]
                self.assertTrue(result["plan"]["board"]["needs_teacher_script"])
                self.assertEqual(result["plan"]["board"]["audience"], "teacher_review_only")
                self.assertEqual(result["spec"]["objects"][0]["type"], "rect")
                self.assertEqual(evidence["annotation"]["type"], kind)
                self.assertLessEqual(evidence["reconstructionEvidence"]["max_error"], 0.01)
                self.assertIn("data:image/svg+xml;base64,", result["plan"]["scene"]["content"]["html"])
                for field in ("box", "annotation", "label", "reconstructionEvidence"):
                    lock = deepcopy(evidence)
                    lock[field] = None
                    self.assertEqual(source.preview(original, target, locked=lock)["status"], "fallback")

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def local(self, markup, lock=None):
        page = source.book.MANIFEST[0]
        html = ('<section id="kp"><p>Source</p>'+markup+'</section>').encode()
        (self.root / page).write_bytes(html)
        return source.preview(course(page, hashlib.sha256(html).hexdigest(), "kp"), "kp",
                              locked=lock, root=self.root)

    def test_bitmap_lock(self):
        file = self.root / "a.png"
        tag = '<img alt="A" src="a.png">'
        file.write_bytes(png(12))
        result = self.local(tag)
        self.assertEqual(result["status"], "preview", result.get("errors"))
        self.assertIn("data:image/png;base64,", result["plan"]["scene"]["content"]["html"])
        file.write_bytes(png(13))
        self.assertEqual(self.local(tag, result["evidence"])["errors"], ["fingerprint_changed"])
        file.write_bytes(png(12)[:-1])
        self.assertEqual(self.local(tag)["status"], "fallback")

    def test_unsafe(self):
        for html in ['<img src="missing.png">', '<img src="../outside">',
                     '<svg viewBox="0 0 4 4"><script>alert(1)</script></svg>',
                     '<svg aria-label="a" viewBox="0 0 4 4"><circle cx="2" cy="2" r="3"/></svg>',
                     '<canvas></canvas>']:
            self.assertEqual(self.local(html)["status"], "fallback")
