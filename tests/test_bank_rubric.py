import unittest

from app.bank_numeric import audit_numeric
from app.bank_rubric import propose_rubric


class BankRubricTests(unittest.TestCase):
    def setUp(self):
        self.steps = ["V = 2 × 3 = 6 V", "Resistance increases."]
        self.q = dict(question="(a) Calculate V. (b) Explain.", kind="mixed",
                      answer=" ".join(self.steps), steps=self.steps)
        self.parts = [dict(reference=self.steps[0], kind="numeric"),
                      dict(reference=self.steps[1], kind="short_text")]

    def test_field_match_is_independent_of_value_order(self):
        report = audit_numeric(self.q, dict(value_list='[["I",2,"A"],["V",6,"V"]]'))
        points = propose_rubric(self.q, self.parts, report)
        self.assertEqual([(1, self.steps[0], "numeric_rule"),
                          (2, self.steps[1], "solution_step")],
                         [(p["part"], p["evidence"], p["method"]) for p in points])
        self.assertIn("单位", points[0]["criterion"])
        self.assertEqual([], propose_rubric(self.q, self.parts[::-1], report))

    def test_anonymous_value_does_not_identify_part(self):
        report = audit_numeric(self.q, dict(value_list='[[null,6,"V"]]'))
        self.assertEqual("solution_step", propose_rubric(self.q, self.parts, report)[0]["method"])

    def test_wrong_numeric_evidence(self):
        report = audit_numeric(self.q, dict(value_list='[["V",3,"V"]]'))
        self.assertEqual([], propose_rubric(self.q, self.parts, report))
        bad = "V = 2 × 3 = 7 V"
        q = dict(question="Calculate V.", answer=bad, steps=[bad])
        self.assertEqual([], propose_rubric(q, [dict(reference=bad, kind="numeric")], {}))

    def test_visual(self):
        q = dict(self.q, question="Draw the diagram.")
        self.assertEqual([], propose_rubric(q, self.parts, {}))
        self.parts[0]["kind"] = "drawing"
        self.assertEqual([2], [p["part"] for p in propose_rubric(self.q, self.parts, {})])

    def test_unsplit_multipart(self):
        for q in (self.q, dict(self.q, kind="numeric"),
                  dict(self.q, question="Calculate.", kind="numeric", sub_parts=2)):
            self.assertEqual([], propose_rubric(q, [dict(reference=q["answer"])], {}))

    def test_reference_fallback_and_clipped_number(self):
        q = dict(self.q, steps=["6 V"], answer="16 V. Resistance increases.")
        self.parts[0]["reference"] = "16 V."
        points = propose_rubric(q, self.parts, {})
        self.assertEqual("part_reference", points[0]["method"])
        self.assertEqual("16 V.", points[0]["evidence"])
        self.parts[0]["reference"] = "6 V"
        self.assertEqual([], propose_rubric(q, self.parts, {}))
