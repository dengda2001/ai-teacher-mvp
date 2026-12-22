import unittest

from app.bank_maths import extract_candidates


class MathsCandidatesTest(unittest.TestCase):
    def test_isolate_and_filter(self):
        html = """
        <article class="question quiz-card" id="old">Imported</article>
        <article class="question-card worked-example">Example</article>
        <article id="p1" class="card question"><p>Find i<sup>38</sup></p>
        <svg><text>label</text></svg><script>secret</script>
        <details class="solution"><summary>Show</summary><p>−1</p></details>
        Extra answer</article>
        <article id="p2" class="question-card practice-question">Prove
        <math><mi>n</mi><annotation encoding="application/x-tex">n^2</annotation></math>
        <details class="solution">Proof</details></article>"""
        self.assertEqual(extract_candidates(html), [
            dict(anchor="p1", question="Find i^(38) [diagram]", answer="−1", kind="unclassified"),
            dict(anchor="p2", question="Prove n^2", answer="Proof", kind="unclassified"),
        ])

    def test_fraction_and_missing_answer(self):
        html = """<article class="practice-question" id="exam-1">
        <span class="fraction"><span class="numerator">5</span><span class="denominator">7</span></span>
        </article>"""
        row, = extract_candidates(html)
        self.assertEqual(row["question"], "(5)/(7)")
        self.assertEqual(row["answer"], "")
        with self.assertRaises(ValueError):
            extract_candidates(html * 2)
