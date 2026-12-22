import unittest

from llm.numeric_input import parse_quantity


class NumericInputTests(unittest.TestCase):
    def test_quantities(self):
        for text, unit, value in [
            ("2x3x2", "J", 12), ("2 X (3+3)", "J", 12), ("3^2*4*240", "J", 8640),
            ("3*3*4*4*60", "J", 8640), ("3x3x4x240", "J", 8640),
            ("My answer is 2*3*2 = 12 J.", "J", 12),
            ("答案：50/2＝25 A。", "A", 25), ("Result: 0,005 kA", "A", 5),
            ("2*3*2", "J", 12), ("50/2", "A", 25), ("0.05 kA", "A", 50),
            ("5 × 10¹", "A", 50), ("5,0", "A", 5), ("I = 50000 mA = 50 A", "A", 50),
            ("电流为 5e1 A。", "A", 50), ("The answer is 4 ohms.", "Ω", 4),
            ("(3+1)÷2 kJ", "J", 2000), ("56 min", "h", 56/60),
            ("1 h", "s", 3600), ("3600000 J", "kWh", 1), ("€2,69", "EUR", 2.69),
            ("2^3^2", "", 512), ("-2**2", "", -4), ("10⁻²", "", .01),
            ("81.3%", "%", 81.3), ("500g", "kg", .5),
        ]:
            with self.subTest(text=text):
                self.assertAlmostEqual(parse_quantity(text, unit), value)

    def test_invalid(self):
        for text in [
            "1,000", "12,345 A", "2*1,000", "5..", "5.。", "5。。", "5 A..",
            "5e-999", "5 kAA", "答案：5=6 A", "The answer is 4 A = 5 A",
            "", "1/0", "50 J", "50A = 51A", "50 A or 40 A", "50A + 1A",
            "1 2", "1,2,3", "(5", "2)", "1+", "1e500", "nan", "inf",
            "2^101", "(-1)^.5", "__import__('os')", "2+" * 40 + "2", "1"*257,
            "5 A = 5 W", "5²2", "I = ", "²", "50 A extra",
        ]:
            with self.subTest(text=text):
                self.assertIsNone(parse_quantity(text, "A"))
