import json
import unittest

from app.bank_examples import extract_examples
from app.ch23_source import Dom, find_all


def parse(html):
    dom = Dom()
    dom.feed(html)
    dom.close()
    return dom.root


class BankExamplesTest(unittest.TestCase):
    def test_answer_boundary_and_source_positions(self):
        root = parse("""
        <section><article class="card worked-example">
          <div class="eyebrow">Example</div><p>Find x<sup>2</sup>.</p>
          <table><tr><td>A</td><td>B</td></tr></table>
          <svg><text>private label</text></svg>
          <details class="hint">hint</details>
          <div class="steps">Solve <script>bad()</script><svg></svg></div>
          <p class="answer">Final</p>
        </article></section>""")
        item, = extract_examples(root)
        self.assertEqual(item["question"], "Find x^{2}.\nA | B |\n[diagram]")
        self.assertEqual(item["answer"], "Solve [diagram]\nFinal")
        nodes = find_all(root)
        self.assertTrue(nodes[item["source_index"] - 1].has_cls("worked-example"))
        self.assertEqual([(v["side"], nodes[v["element"]-1].tag) for v in item["visuals"]],
                         [("question", "table"), ("question", "svg"), ("answer", "svg")])
        self.assertEqual(json.loads(json.dumps(item)), item)

    def test_formula_and_non_examples(self):
        root = parse(r"""
        <article class="quiz-card worked-example"><p>quiz</p><div class="steps">a</div></article>
        <div class="worked-example"><p>No solution</p></div>
        <article class="worked-example"><div class="question-body">
         <math><mi>x</mi><annotation encoding="application/x-tex">x^3</annotation></math>
         <span class="fraction"><span class="numerator">4</span><span class="denominator">7</span></span>
        </div><div class="question-parts"><div class="worked-steps">solve</div></div></article>
        <div class="worked-example"><p>A</p><details class="solution"><summary>show</summary>B</details></div>
        """)
        a, b = extract_examples(root)
        self.assertEqual(a["question"], r"\(x^3\) (4)/(7)")
        self.assertEqual(a["answer"], "solve")
        self.assertEqual(b["answer"], "B")
        self.assertEqual([a["anchor"], b["anchor"]], ["worked-example-3", "worked-example-4"])

    def test_unwrapped_force_solution(self):
        root = parse("""
        <div class="worked-example"><div class="worked-label">Example</div><h4>Forces</h4>
        <p>Find F</p><p>Choose positive direction</p><div class="equation">F=ma</div>
        <div class="equation">F=5</div></div>""")
        item, = extract_examples(root)
        self.assertEqual(item["question"], "Forces\nFind F")
        self.assertEqual(item["answer"], "Choose positive direction\nF=ma\nF=5")
