import json
import unittest

from app.bank_numeric import audit_numeric


def audit(answer, values):
    return audit_numeric({"answer": answer, "kind": "numeric"},
                         {"value_list": json.dumps(values)})


class NumericAuditTest(unittest.TestCase):
    def test_operand_extracted_instead_of_current(self):
        report = audit("Ifault = 230/4.6 = 50 A.Earth bonding", [["Ifault", 230, "/"]])
        self.assertAlmostEqual(report["checks"][0]["calculated"], 50)
        self.assertEqual(set(report["flags"]), {"numeric_unit_suspect", "numeric_operand",
                                               "numeric_value_mismatch", "numeric_unit_mismatch"})

    def test_multifield_rounding_and_grouped_digits(self):
        report = audit("R = 3.0/0.045 = 66.7 Ω.W = 1500 × 120 = 180 000 J.",
                       [["R", 66.7, "Ω"], ["W", 180000, "J"]])
        self.assertFalse(report["flags"])
        self.assertEqual(len(report["checks"]), 2)

    def test_duplicate_fields(self):
        flags = audit("R = 1.5/0.030 = 50 Ω.R = 3.0/0.045 = 66.7 Ω.", [["R", 66.7, "Ω"]])["flags"]
        self.assertEqual(flags, ["numeric_multiple_results"])

    def test_arithmetic(self):
        self.assertIn("numeric_calc_mismatch", audit("2*3*2 = 14", [[None, 14, ""]])["flags"])
        for expr in ["2**1000", "2//3", "2/0", "f(12)", "12 + x", "1<<2"]:
            self.assertEqual(audit(expr + " = 1", [])["checks"], [])

    def test_grouped_digits(self):
        result = audit("W = 4.3 × 3.6 × 10⁶ = 15 480 000 J.", [["W", 0, "J"]])
        self.assertIn("numeric_group_truncated", result["flags"])

    def test_invalid_specs(self):
        for data in ["{", "[2]", '[[null, NaN, "A"]]']:
            report = audit_numeric({"kind": "numeric"}, {"value_list": data})
            self.assertIn("numeric_spec_invalid", report["flags"])
            json.dumps(report, allow_nan=False)
