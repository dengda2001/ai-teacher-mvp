import unittest

from app.bank_chem import extract_candidates


class ChemistryCandidatesTest(unittest.TestCase):
    def test_exercise_keeps_context_without_worked_answer(self):
        html = """<article class="calc-card" id="ex">
        <p>H<sub>2</sub> ⇌ 2H, K = 999</p>
        <details class="solution">Worked answer</details>
        <div class="quiz-inline"><p>Find K in mol L<sup>-1</sup></p><form>Check</form>
        <details class="solution"><summary>Reveal</summary>18</details></div>
        </article>"""
        self.assertEqual(extract_candidates(html), [{
            "kind": "numeric", "anchor": "ex/quiz-inline-1",
            "question": "H_{2} ⇌ 2H: Find K in mol L^{-1}", "answer": "18",
        }])

    def test_exam_parts_share_solution_without_hints(self):
        html = """<article class="exam-card" id="sec">
        <div class="sec-original"><p>(i) A</p><p>(ii) B</p></div>
        <details class="hint">Hint</details>
        <details class="solution exam-solution"><p>C</p><p>D</p></details></article>"""
        self.assertEqual(extract_candidates(html), [{
            "kind": "mixed", "anchor": "sec", "question": "(i) A (ii) B", "answer": "C D",
        }])

    def test_choice_by_value_and_missing_key(self):
        card = """<fieldset class="quiz-card" data-q="2"><legend>Choose</legend>
        <label class="quiz-option"><input value="1">A</label>
        <label class="quiz-option"><input value="0">B</label></fieldset>"""
        key = """<script>const quizData = [{"number":2,"correct":0,"explanation":"Why"}];</script>"""
        self.assertEqual(extract_candidates(card + key), [{
            "kind": "mc", "anchor": "review-q2", "question": "Choose [1] A [0] B", "answer": "[0] B Why",
        }])
        self.assertEqual(extract_candidates(card)[0]["answer"], "")
        with self.assertRaises(ValueError):
            extract_candidates(card + card)
