import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from app import openmaic_new_book as source
from app.openmaic_questions import Questions

A, B = "one.html", "two.html"
TEACHER = "teacher"
PRESSURE = dict(path=A, target="pressure")
HEAT = dict(path=B, target="heat")
ANSWER = '<b class="answer">SECRET A</b>'
EXPLANATION = '<p class="explanation">SECRET E</p>'


def card(stem, ref=""):
    return (f'<article class="quiz-card" data-kp="{ref}"><p data-answer="SECRET">{stem}</p>'
            f'<details class="solution">{ANSWER}{EXPLANATION}</details></article>')


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        manifest = patch.object(source, "MANIFEST", (A, B))
        manifest.start()
        self.addCleanup(manifest.stop)
        (root / B).write_text('<main><section id="heat"><h2>Heat</h2>' + card("Calculate.") + '</section></main>')
        self.book = source.NewBook(root / "book.db", root)
        self.repo = Questions(self.book, TEACHER)

    def write(self, body, after=""):
        (self.book.root / A).write_text('<main><section id="pressure"><h2>Pressure</h2>' + body
                                       + '</section>' + after + '</main>')
        for entry in self.book.sync()["files"]:
            self.book.approve(entry["revision"], TEACHER)

    def approve(self, *links):
        for link in links:
            lessons = self.repo.lessons
            lessons.approve(lessons.draft(**link), TEACHER)

    def test_source_release_isolation_and_fallback(self):
        self.write(card("Compare."))
        with self.assertRaises(PermissionError):
            self.repo.draft([A], actor="student")
        draft = self.repo.draft([A], actor=TEACHER)
        q, = draft["questions"]
        for part, raw in [(q["question"], card("Compare.")), (q["answers"][0], ANSWER),
                          (q["explanations"][0], EXPLANATION)]:
            self.assertEqual(part["sha256"], hashlib.sha256(raw.encode()).hexdigest())
        with self.assertRaises(ValueError):
            self.repo.publish(draft, actor=TEACHER)
        self.approve(PRESSURE)
        with self.assertRaises(PermissionError):
            self.repo.publish(draft, actor="student")
        first = self.repo.publish(draft, actor=TEACHER)
        self.assertNotIn("SECRET", json.dumps(self.repo.live()))
        with self.assertRaises(ValueError):
            Questions(self.book, "other").released(first)
        self.approve(HEAT)
        second = self.repo.publish(self.repo.draft([B], actor=TEACHER), actor=TEACHER)
        self.assertEqual(len(self.repo.live()["lessons"]), 2)
        self.assertEqual(len(self.repo.released(first)["lessons"]), 1)
        forged = self.repo.draft([A], actor=TEACHER)
        forged["questions"][0]["answers"][0]["html"] = "AI"
        with self.assertRaisesRegex(ValueError, "question_drift"):
            self.repo.publish(forged, actor=TEACHER)
        self.write(card("Changed."))
        with self.assertRaisesRegex(ValueError, "lesson_drift"):
            self.repo.publish(self.repo.draft([A], actor=TEACHER), actor=TEACHER)
        self.assertEqual(self.repo.live()["revision"], second)
        with closing(sqlite3.connect(self.book.db)) as conn, conn:
            conn.execute("UPDATE question_releases SET payload='{}' WHERE revision=?", (second,))
        self.assertEqual(self.repo.live()["revision"], first)

    def test_cross_chapter_and_review(self):
        self.write(card("Both.", "pressure,two.html#heat") + card("Conflict.", "two.html#heat"),
                   card("Pressur?") + card("Unknown?"))
        self.approve(PRESSURE, HEAT)
        draft = self.repo.draft([A, B], actor=TEACHER)
        both, clash, fuzzy, missing, single = draft["questions"]
        self.assertEqual([q["status"] for q in draft["questions"]],
                         ["exact", "conflict", "fuzzy", "unlinked", "exact"])
        self.assertEqual(both["links"], [PRESSURE, HEAT])
        self.assertEqual(single["links"], [HEAT])
        self.assertEqual(draft["review"], [clash["id"], fuzzy["id"], missing["id"]])
        with self.assertRaisesRegex(ValueError, "review_required"):
            self.repo.publish(draft, actor=TEACHER)
        decisions = {key: [PRESSURE] for key in draft["review"]}
        self.repo.publish(draft, actor=TEACHER, resolutions=decisions)
        self.assertEqual(self.repo.live()["questions"][3]["links"], [PRESSURE])

    def test_formal_action_only(self):
        self.write(card("Compare."))
        self.approve(PRESSURE)
        rev = self.repo.publish(self.repo.draft([A], actor=TEACHER), actor=TEACHER)
        qid = self.repo.live()["questions"][0]["id"]
        prompt = dict(kind="question", stage="practice", actions=[dict(id="submit")],
                      question_id=qid, prompt_id="p", kp_id="pressure")
        payload = dict(prompt_id="p", questionVersionId=qid, attemptId="attempt:p", kpId="pressure",
                       lesson_session_id="s", practice_kind="practice", input="x", verdict="correct",
                       mastery=True, unlocks_gate=True)
        def submit():
            return self.repo.formal_submit(rev, A, payload, dict(prompt=prompt, version=7),
                                           dict(lesson_id="s"), action_id="a")
        self.assertEqual(submit(), dict(type="submit", action_id="a", expected_version=7, input="x"))
        payload["questionVersionId"] = "other"
        with self.assertRaises(ValueError):
            submit()

    def test_projection_and_explicit_rollback(self):
        self.write(card('x<sup>2</sup> <svg><circle r="1"/></svg><ol><li>A</li><li>B</li></ol>'))
        self.approve(PRESSURE, HEAT)
        first = self.repo.publish(self.repo.draft([A], actor=TEACHER), actor=TEACHER)
        question, = self.repo.live()["questions"]
        self.assertIn("x^{2}", question["stem"])
        for fragment in ("<sup>2</sup>", "data:image/svg+xml;base64,", "<li", ">B</li>"):
            self.assertIn(fragment, question["document"])
        second = self.repo.publish(self.repo.draft([B], actor=TEACHER), actor=TEACHER)
        with self.assertRaises(PermissionError):
            self.repo.rollback(second, actor="student")
        restored = self.repo.rollback(second, actor=TEACHER)
        self.assertEqual(self.repo.live(), dict(self.repo.released(first), revision=restored))
        self.assertEqual(len(self.repo.released(second)["lessons"]), 2)
        self.write(card('x<sup>2</sup> <svg><circle r="1"/></svg><select><option>pick one</option></select>'))
        with self.assertRaisesRegex(ValueError, "unsupported_question_control"):
            self.repo.draft([A], actor=TEACHER)

    def test_real_pilots_publish_selected_kps(self):
        from app.openmaic_conversion import PILOTS

        paths = tuple(path for path, _ in PILOTS)
        with patch.object(source, "MANIFEST", paths):
            for path in paths:
                destination = self.book.root / path
                destination.parent.mkdir(exist_ok=True)
                destination.write_bytes((source.ROOT / path).read_bytes())
            for entry in self.book.sync()["files"]:
                if entry["path"] in paths:
                    self.book.approve(entry["revision"], TEACHER)
            # The circles lesson teaches the topic. Its questions reside in the workbook.
            targets = [*PILOTS, (next(p for p in paths if p.startswith("Maths/")), "workbook")]
            self.approve(*(dict(path=p, target=t) for p, t in targets))
            draft = self.repo.draft(paths, actor=TEACHER, targets=targets)
            self.assertEqual({q["path"] for q in draft["questions"]}, set(paths))
            self.assertTrue(all(q["answers"] and q["explanations"] for q in draft["questions"]))
            decisions = {}
            for q in draft["questions"]:
                if q["target"] == "workbook":
                    self.assertIn(q["id"], draft["review"])
                    target = "circles" if "A rectangle inside a circle" in q["stem"] else "workbook"
                    decisions[q["id"]] = [dict(path=q["path"], target=target)]
            self.assertTrue(any(q["status"] == "fuzzy" for q in draft["questions"]))
            self.repo.publish(draft, actor=TEACHER, resolutions=decisions)
            live = self.repo.live()
            self.assertEqual(len(live["lessons"]), 3)
            self.assertEqual(len(live["questions"]), len(draft["questions"]))
            for question in live["questions"]:
                self.assertEqual(set(question), {"id", "stem", "links", "document", "fields"})
                self.assertNotIn("Show full answer", question["document"])
                self.assertNotIn("data-expected", json.dumps(question))
                if "Trapezium and a semicircular top" in question["stem"]:
                    self.assertEqual(len(question["fields"]), 3)
