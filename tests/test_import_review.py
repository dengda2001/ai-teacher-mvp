"""Deterministic import review rules: auto-approve clean items, queue exceptions."""
from __future__ import annotations

import json
import unittest

from app.import_review import (
    AUTO_APPROVED,
    PENDING_REVIEW,
    RULE_SET,
    evaluate_item,
    item_checksum,
    review_note,
)


def numeric_spec(*fields):
    return json.dumps({"type": "numeric", "fields": list(fields)}, ensure_ascii=False)


def field(key="R", value=4.0, unit="Ω", tolerance=0.05):
    return {"key": key, "label": key, "value": value, "unit": unit, "tolerance": tolerance}


def evaluate(**overrides):
    kwargs = dict(
        code="ch23:q:heat:1",
        purpose=1,
        stem="Calculate the resistance.",
        answer="R = V/I = 12/3.0 = 4.0 Ω.",
        answer_type=0,
        gradeable=1,
        answer_spec=numeric_spec(field()),
        media=[],
        source_answer="R = V/I = 12/3.0 = 4.0 Ω.",
        source_sha256="source-sha",
        declared_review_flags=[],
        source_refs=[{"source": "ch23.html", "anchor": "heat", "number": 1}],
    )
    kwargs.update(overrides)
    return evaluate_item(**kwargs)


def rules(decision):
    return {exception["rule"] for exception in decision["exceptions"]}


class ImportReviewTest(unittest.TestCase):
    def test_clean_numeric_item_is_auto_approved_with_evidence(self):
        decision = evaluate()
        self.assertEqual(decision["decision"], AUTO_APPROVED, decision)
        self.assertEqual(decision["rule_set"], RULE_SET)
        self.assertEqual(decision["decided_by"], "auto_rules")
        self.assertEqual(decision["exceptions"], [])
        self.assertEqual(decision["checks"]["source_answer_values"], "pass")
        self.assertIn("answer_spec_scorable", decision["rules_passed"])
        self.assertTrue(decision["checksum"].startswith("sha256:"))
        self.assertTrue(review_note(decision).startswith("auto-approved:"))

    def test_missing_fields_and_invalid_spec_go_to_review(self):
        self.assertIn("missing_answer", rules(evaluate(answer="   ")))
        self.assertIn("missing_stem", rules(evaluate(stem="")))
        no_fields = evaluate(answer_spec=json.dumps({"type": "numeric", "fields": []}))
        self.assertIn("invalid_answer_spec", rules(no_fields))
        bad_tolerance = evaluate(answer_spec=numeric_spec(field(tolerance=-1)))
        self.assertIn("invalid_answer_spec", rules(bad_tolerance))
        mixed_no_rubric = evaluate(
            answer_spec=json.dumps({
                "type": "numeric",
                "fields": [field()],
                "written": [{"key": "explanation", "label": "Explain"}],
            }),
            stem="Calculate R and explain the graph shape.",
        )
        self.assertIn("invalid_answer_spec", rules(mixed_no_rubric))
        bad_multi = evaluate(
            answer_type=4,
            answer_spec=json.dumps({"type": "multi_part", "parts": [{"id": "a", "label": "A"}]}),
            stem="Calculate R.",
        )
        self.assertIn("invalid_answer_spec", rules(bad_multi))

    def test_multi_subpart_short_text_without_rubric(self):
        decision = evaluate(
            code="ch23:q:home:12",
            stem="State the functions of the meter and distribution box. "
                 "Give the colors of live, neutral, and earth. "
                 "Explain the position of a single-pole appliance switch.",
            answer="The meter measures energy. The distribution box divides circuits. Live: brown.",
            answer_type=3,
            answer_spec=json.dumps({"type": "short_text"}),
            source_answer=None,
        )
        self.assertEqual(decision["decision"], PENDING_REVIEW)
        self.assertIn("multi_subpart_without_rubric", rules(decision))
        self.assertTrue(review_note(decision).startswith("pending review:"))

        single = evaluate(
            code="ch23:q:heat:2",
            stem="Explain what is meant by resistance.",
            answer="Resistance measures the opposition of a component to electric current.",
            answer_type=3,
            answer_spec=json.dumps({"type": "short_text"}),
            source_answer=None,
        )
        self.assertEqual(single["decision"], AUTO_APPROVED)
        self.assertIn("short_text_without_rubric", {a["rule"] for a in single["advisories"]})

    def test_wide_tolerance_and_declared_intermediate_fields(self):
        wide = evaluate(
            answer_spec=numeric_spec(field(key="W", value=15480000.0, unit="J", tolerance=500000.0)),
            answer="W = 4.3 × 3.6 × 10⁶ = 15 480 000 J.",
            source_answer="W = 4.3 × 3.6 × 10⁶ = 15 480 000 J.",
        )
        self.assertEqual(wide["decision"], PENDING_REVIEW)
        self.assertIn("wide_tolerance", rules(wide))

        declared = evaluate(
            code="ch23:q:energy:20",
            declared_review_flags=["intermediate_fields"],
            stem="Calculate the energy use and cost.",
            answer="W = 8.40 kWh. Cost = €2.69.",
            answer_spec=numeric_spec(
                field(key="time_h", value=0.9333, unit="h", tolerance=0.01),
                field(key="W_kWh", value=8.4, unit="kWh", tolerance=0.05),
                field(key="cost_eur", value=2.69, unit="EUR", tolerance=0.02),
            ),
            source_answer="Total time = 0.9333 h. W = 8.40 kWh. Cost = €2.69.",
        )
        self.assertEqual(declared["decision"], PENDING_REVIEW)
        self.assertIn("intermediate_fields", rules(declared))

        small_tolerance = evaluate(
            answer_spec=numeric_spec(field(key="I_each", value=0.2, unit="A", tolerance=0.01)),
            source_answer="Each lamp takes I = 46/230 = 0.20 A.",
        )
        self.assertNotIn("wide_tolerance", rules(small_tolerance))

    def test_media_references_need_existing_renderable_assets(self):
        missing = evaluate(media=[{"path": "missing.svg"}], media_exists=lambda _: False)
        self.assertIn("missing_media_asset", rules(missing))
        unverifiable = evaluate(media=[{"id": "figure-1"}], media_exists=lambda _: True)
        self.assertIn("missing_media_asset", rules(unverifiable))
        invalid = evaluate(media="not-a-list", media_exists=lambda _: True)
        self.assertIn("missing_media_asset", rules(invalid))
        clean = evaluate(media=[{"path": "ok.png"}], media_exists=lambda path: path == "ok.png")
        self.assertEqual(clean["decision"], AUTO_APPROVED)

    def test_source_and_extracted_spec_checks(self):
        mismatch_source = evaluate(answer="R = 9.0 Ω.", source_answer="R = 9.0 Ω.")
        self.assertEqual(mismatch_source["decision"], PENDING_REVIEW)
        self.assertIn("seed_value_missing_from_source", rules(mismatch_source))

        extracted_bad = [{"key": "R", "value": 9.0, "unit": "Ω"}]
        verified = evaluate(extracted_spec=extracted_bad)
        self.assertEqual(verified["decision"], AUTO_APPROVED)
        self.assertIn("extracted_spec_mismatch", {a["rule"] for a in verified["advisories"]})

        unverified = evaluate(extracted_spec=extracted_bad, seed_verified=False)
        self.assertEqual(unverified["decision"], PENDING_REVIEW)
        self.assertIn("extracted_spec_mismatch", rules(unverified))

    def test_drawing_is_never_auto_approved(self):
        decision = evaluate(
            code="ch23:q:filament:5",
            stem="Draw a circuit diagram to show the experiment.",
            answer="Use the circuit diagram above.",
            answer_type=3,
            gradeable=0,
            answer_spec=json.dumps({"type": "short_text"}),
            source_answer=None,
            source_sha256="source-sha",
        )
        self.assertEqual(decision["decision"], PENDING_REVIEW)
        self.assertTrue({"unscorable_item", "manual_drawing_grading"} <= rules(decision))

    def test_checksum_is_stable_and_content_sensitive(self):
        first = item_checksum(
            code="c", stem="s", answer="a", answer_type=3, gradeable=1,
            answer_spec=json.dumps({"type": "short_text"}), media=[], source_refs=[],
        )
        second = item_checksum(
            code="c", stem="s", answer="a", answer_type=3, gradeable=1,
            answer_spec=json.dumps({"type": "short_text"}), media=[], source_refs=[],
        )
        changed = item_checksum(
            code="c", stem="s2", answer="a", answer_type=3, gradeable=1,
            answer_spec=json.dumps({"type": "short_text"}), media=[], source_refs=[],
        )
        self.assertEqual(first, second)
        self.assertNotEqual(first, changed)


if __name__ == "__main__":
    unittest.main()
