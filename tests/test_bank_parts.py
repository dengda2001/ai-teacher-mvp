import copy
import unittest

from app.bank_parts import propose_parts
from app.ch23_source import CHAPTER_CODE


class BankPartsTests(unittest.TestCase):
    def test_ch23(self):
        cases = [
            ("filament:6", "0.030 A at 1.5 V and 0.045 A at 3.0 V. Explain the graph shape.",
             ["50 Ω", "66.7 Ω", "more collisions", "less steep"], "斜率", 3),
            ("earth:13", "230 V 4.6 Ω earth bonding",
             ["50 A", "reduce voltage differences", "disconnect"], "电位差", 2),
            ("water:21", "4.3 kWh 10 °C to 65 °C 4180 Give two reasons",
             ["15 480 000 J", "55 K", "67.3 kg", "assumes", "tank and surroundings"], "两个不同", 2),
        ]
        for key, question, steps, criterion, count in cases:
            with self.subTest(key=key):
                q = dict(id=f"{CHAPTER_CODE}:{key}", question=question,
                         steps=steps, answer=" ".join(steps), kind="numeric")
                original = copy.deepcopy(q)
                parts = propose_parts(q)
                self.assertEqual(original, q)
                self.assertEqual(count, len(parts))
                self.assertEqual(parts[-1]["kind"], "short_text")
                self.assertIn(criterion, parts[-1]["rubric"])
                self.assertTrue(all(p["reference"] and p["needs_review"] for p in parts))
                self.assertNotIn("disconnect", parts[-1]["reference"])
                self.assertEqual(len(propose_parts({**q, "answer": "changed"})), 1)

    def test_math_matching_labels(self):
        q = dict(question="Row.(a)Find orders.(b)Fix Alex.(c)Group two.",
                 answer="(a)720(b)120(c)240")
        parts = propose_parts(q)
        self.assertEqual([p["reference"] for p in parts], ["720", "120", "240"])
        self.assertTrue(all(p["prompt"].startswith("Row.") for p in parts))
        self.assertEqual(len(propose_parts({**q, "answer": "(a)720(c)240"})), 1)
        self.assertEqual(len(propose_parts(dict(question="f(a)+f(b)=3", answer="f(a)+f(b)=3"))), 1)

    def test_chemistry_and_drawing(self):
        q = dict(id="didnt-check-chem-more-families-of-organic-compounds:structures:1",
                 question="CH3CH2CHO family, molecular formula and –CHO",
                 answer="aldehyde C3H6O double-bonded to oxygen and bonded to hydrogen",
                 kind="numeric")
        self.assertEqual([p["kind"] for p in propose_parts(q)], ["short_text"] * 3)
        self.assertEqual(propose_parts(dict(question="Draw a circuit."))[0]["kind"], "drawing")
