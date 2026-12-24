"""T43.2 deterministic default lesson plan, validator, and fixture tests."""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app.lesson_plan as lp
import app.source_units as su
from llm.planner import LLMPlanner

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/t43"
PHYSICS_SRC = ROOT / "data/source/ch23.html"
MATHS_SRC = ROOT / "data/source/new-book/didnt check/Maths/7. financial_maths.html"
LESSON_STRUCT = ROOT / "data/lesson_struct.json"


def _structure(stem: str) -> dict:
    path = FIXTURES / f"{stem}.units.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _unit_map(structure: dict) -> dict[str, dict]:
    return {u["unit_id"]: u for u in structure["units"]}


def _target_plan(plan: dict, target: str) -> dict:
    return next(t for t in plan["targets"] if t["target"] == target)


def _errors(result: dict, code: str) -> list[dict]:
    return [e for e in result["errors"] if e["code"] == code]


def _ancestors_by_id(unit: dict, units: dict[str, dict]) -> list[dict]:
    result = []
    parent = unit.get("parent")
    while parent and parent in units:
        result.append(units[parent])
        parent = units[parent].get("parent")
    return result


class DefaultPlanGenerationTests(unittest.TestCase):
    def test_maths_proof_keeps_assumptions_and_conclusion_together(self) -> None:
        structure = _structure("minimal_maths_proof")
        plan = lp.build_default_plan(structure)
        self.assertEqual(plan["schema"], lp.PLAN_SCHEMA)
        self.assertEqual(plan["rules_version"], lp.RULES_VERSION)
        self.assertEqual(plan["status"], "ok")
        check = lp.validate_default_plan(plan, structure)
        self.assertTrue(check["valid"], check["errors"])
        units = _unit_map(structure)
        target = _target_plan(plan, "sum-proof")
        proof_segment = next(
            seg for seg in target["segments"]
            if any(units[uid]["text"].startswith("Assumption:") for uid in seg["main_units"])
        )
        texts = [units[uid]["text"] for uid in proof_segment["main_units"]]
        self.assertTrue(any(t.startswith("Assumption:") for t in texts))
        self.assertTrue(any(t.startswith("Conclusion:") for t in texts))
        self.assertIn("formula", proof_segment["display_intent"])
        self.assertEqual(proof_segment["source"]["locators"][0]["path"], structure["source"]["path"])
        # The proof itself is not split at a fixed character limit.
        proof_text = " ".join(texts)
        self.assertGreater(len(proof_text), 500)
        self.assertIn("(k + 1)", proof_text)
        self.assertIn("every positive integer n", proof_text)
        # All proof units belong to exactly one segment.
        proof_unit_ids = {
            uid for uid, unit in units.items()
            if unit["target"] == "sum-proof"
            and unit["kind"] not in {"section"}
            and unit["visibility"] == "student"
            and unit["role"] == "content"
        }
        main_ids = [
            uid for seg in target["segments"] for uid in seg["main_units"]
        ]
        self.assertEqual(len(main_ids), len(set(main_ids)))
        self.assertEqual(set(main_ids), proof_unit_ids)

    def test_physics_experiment_keeps_safety_figure_and_method_together(self) -> None:
        structure = _structure("minimal_physics_experiment")
        plan = lp.build_default_plan(structure)
        self.assertTrue(lp.validate_default_plan(plan, structure)["valid"])
        units = _unit_map(structure)
        target = _target_plan(plan, "filament")
        experiment_segments = [
            seg for seg in target["segments"]
            if seg["display_intent"] == "experiment"
        ]
        self.assertEqual(len(experiment_segments), 1)
        segment = experiment_segments[0]
        texts = [units[uid]["text"] for uid in segment["main_units"]]
        self.assertTrue(any(t.startswith("Experiment:") for t in texts))
        self.assertTrue(any(t.startswith("Safety:") for t in texts))
        self.assertTrue(any("Measuring the current through a filament bulb" in t for t in texts))
        method_items = [
            uid for uid in segment["main_units"]
            if units[uid]["kind"] == "list_item"
        ]
        self.assertEqual(len(method_items), 6)
        self.assertEqual(len(segment["assets"]), 1)
        self.assertEqual(segment["assets"][0]["kind"], "svg")
        self.assertTrue(segment["assets"][0]["available"])
        # Real tracked chapter: the experiment container also remains a single segment.
        real = su.read_source_structure(PHYSICS_SRC, root=ROOT)
        real_plan = lp.build_default_plan(real)
        self.assertTrue(lp.validate_default_plan(real_plan, real)["valid"])
        real_units = _unit_map(real)
        real_target = _target_plan(real_plan, "filament")
        exp_segments = [s for s in real_target["segments"] if s["display_intent"] == "experiment"]
        self.assertEqual(len(exp_segments), 1)
        texts = [real_units[uid]["text"] for uid in exp_segments[0]["main_units"]]
        self.assertTrue(any(t.startswith("Safety:") for t in texts))
        self.assertTrue(any("Measuring the current through a filament bulb" in t for t in texts))
        self.assertEqual(len([t for t in texts if t.startswith(("With the switch", "Set the rheostat", "Keep the supply", "At each setting", "Plot current", "Repeat readings"))]), 6)

    def test_long_list_groups_by_stage_without_four_segment_cap(self) -> None:
        structure = _structure("minimal_long_list")
        plan = lp.build_default_plan(structure)
        self.assertTrue(lp.validate_default_plan(plan, structure)["valid"])
        target = _target_plan(plan, "long-procedure")
        self.assertGreater(len(target["segments"]), 4)
        units = _unit_map(structure)
        all_items = [uid for uid, u in units.items() if u["kind"] == "list_item"]
        seen: list[str] = []
        for index, segment in enumerate(target["segments"], 1):
            items = [uid for uid in segment["main_units"] if units[uid]["kind"] == "list_item"]
            self.assertLessEqual(len(items), lp.LIST_STAGE_MAX_ITEMS)
            seen.extend(items)
            self.assertTrue(segment["title"].endswith(f"({index}/{len(target['segments'])})"))
            if index > 1:
                self.assertEqual(len(segment["context_units"]), 1)
                self.assertEqual(units[segment["context_units"][0]]["kind"], "heading")
        self.assertEqual(seen, all_items)  # original order, no overlap, no omission
        self.assertEqual(len(seen), 20)

    def test_same_figure_reused_as_context_without_duplicate_main(self) -> None:
        structure = _structure("minimal_reused_figure")
        plan = lp.build_default_plan(structure)
        check = lp.validate_default_plan(plan, structure)
        self.assertTrue(check["valid"], check["errors"])
        units = _unit_map(structure)
        figure_id = next(uid for uid, u in units.items() if u["kind"] == "figure")
        target = _target_plan(plan, "reused-figure")
        main_occurrences = [
            seg["segment_id"] for seg in target["segments"] if figure_id in seg["main_units"]
        ]
        context_occurrences = [
            seg["segment_id"] for seg in target["segments"] if figure_id in seg["context_units"]
        ]
        self.assertEqual(len(main_occurrences), 1)
        self.assertEqual(len(context_occurrences), 1)
        self.assertNotEqual(main_occurrences[0], context_occurrences[0])
        for seg in target["segments"]:
            if seg["segment_id"] in main_occurrences + context_occurrences:
                self.assertIn(figure_id, [a["unit_id"] for a in seg["assets"]])
        self.assertGreaterEqual(check["stats"]["context_refs"], 1)

    def test_short_paragraphs_are_not_split_further(self) -> None:
        structure = _structure("minimal_short_paragraphs")
        plan = lp.build_default_plan(structure)
        self.assertTrue(lp.validate_default_plan(plan, structure)["valid"])
        target = _target_plan(plan, "short-note")
        self.assertEqual(len(target["segments"]), 1)
        units = _unit_map(structure)
        main = target["segments"][0]["main_units"]
        kinds = [units[uid]["kind"] for uid in main]
        self.assertEqual(kinds.count("paragraph"), 3)
        self.assertEqual(kinds.count("equation"), 1)

    def test_renamed_labels_and_source_order(self) -> None:
        structure = _structure("minimal_renamed_reordered")
        plan = lp.build_default_plan(structure)
        self.assertTrue(lp.validate_default_plan(plan, structure)["valid"])
        self.assertEqual([t["target"] for t in plan["targets"]], ["second-topic", "first-topic"])
        self.assertEqual(
            [s["title"] for s in plan["targets"][0]["segments"]],
            ["Renamed heading Z", "Step omega"],
        )
        units = _unit_map(structure)
        for target in plan["targets"]:
            for segment in target["segments"]:
                for uid in segment["main_units"]:
                    self.assertEqual(units[uid]["target"], target["target"])
                    self.assertNotIn("Renamed", uid)

    def test_deterministic_and_zero_model_calls(self) -> None:
        structure = su.read_source_structure(PHYSICS_SRC, root=ROOT)
        structure2 = su.read_source_structure(PHYSICS_SRC, root=ROOT)
        with patch.object(LLMPlanner, "plan_segments", side_effect=AssertionError("planner must not be called")):
            first = lp.build_default_plan(structure)
            second = lp.build_default_plan(structure2)
        self.assertEqual(first, second)
        maths = su.read_source_structure(MATHS_SRC, root=ROOT)
        self.assertEqual(lp.build_default_plan(maths), lp.build_default_plan(su.read_source_structure(MATHS_SRC, root=ROOT)))

    def test_real_maths_proof_keeps_assumptions_and_conclusion_together(self) -> None:
        structure = su.read_source_structure(MATHS_SRC, root=ROOT)
        plan = lp.build_default_plan(structure)
        self.assertTrue(lp.validate_default_plan(plan, structure)["valid"])
        units = _unit_map(structure)
        for target_name, heading_text in (
            ("loans", "The repayment formula follows from present value"),
            ("series-saving", "The finite sum follows from subtraction"),
        ):
            target = _target_plan(plan, target_name)
            proof_units = [
                uid for uid, unit in units.items()
                if unit["target"] == target_name
                and unit["visibility"] == "student"
                and unit["role"] == "content"
                and unit["order"] >= next(
                    u["order"] for u in structure["units"] if u["text"] == heading_text
                )
                and unit["kind"] not in {"example", "solution"}
                and not any(
                    anc["kind"] in {"example", "question", "solution"}
                    for anc in _ancestors_by_id(unit, units)
                )
            ]
            # The proof heading and all following teaching content before the next
            # heading/example stay in one segment (no split between assumption and result).
            proof_units = [uid for uid in proof_units if units[uid]["order"] < min(
                [u["order"] for u in structure["units"]
                 if u["target"] == target_name and u["kind"] in {"example", "question"}
                 and u["order"] > units[proof_units[0]]["order"]] or [10**9]
            )]
            segments_with = [
                seg for seg in target["segments"]
                if set(proof_units) & set(seg["main_units"])
            ]
            self.assertEqual(len(segments_with), 1, (target_name, [s["title"] for s in segments_with]))
            self.assertTrue(set(proof_units) <= set(segments_with[0]["main_units"]))
            self.assertGreaterEqual(len(proof_units), 6)

    def test_committed_plan_and_check_fixtures_reproduce(self) -> None:
        for stem in (
            "minimal_physics_experiment",
            "minimal_maths_proof",
            "minimal_long_list",
            "minimal_reused_figure",
            "minimal_short_paragraphs",
            "minimal_renamed_reordered",
        ):
            with self.subTest(fixture=stem):
                structure = _structure(stem)
                expected_plan = json.loads((FIXTURES / f"{stem}.plan.json").read_text(encoding="utf-8"))
                expected_check = json.loads((FIXTURES / f"{stem}.check.json").read_text(encoding="utf-8"))
                plan = lp.build_default_plan(structure)
                self.assertEqual(plan, expected_plan)
                self.assertEqual(lp.validate_default_plan(plan, structure), expected_check)
                self.assertTrue(expected_check["valid"])

    def test_legacy_block_mapping_is_preserved(self) -> None:
        structure = su.read_source_structure(PHYSICS_SRC, root=ROOT)
        legacy_struct = json.loads(LESSON_STRUCT.read_text(encoding="utf-8"))
        legacy = su.legacy_from_lesson_struct(legacy_struct)
        plan = lp.build_default_plan(structure, legacy=legacy)
        check = lp.validate_default_plan(plan, structure)
        self.assertTrue(check["valid"], check["errors"])
        self.assertEqual(plan["legacy"]["status"], "ok")
        self.assertTrue(plan["legacy"]["blocks"])
        assigned = {
            legacy_id
            for target in plan["targets"]
            for segment in target["segments"]
            for legacy_id in segment["legacy_block_ids"]
        }
        self.assertEqual(
            {block["legacy_id"] for block in plan["legacy"]["blocks"]} - assigned,
            set(),
        )
        filament = _target_plan(plan, "filament")
        experiment_segment = next(s for s in filament["segments"] if s["display_intent"] == "experiment")
        self.assertTrue({"filament:b5", "filament:b6", "filament:b7"} <= set(experiment_segment["legacy_block_ids"]))
        alignment = su.align_legacy(structure, legacy)
        checked = lp.validate_default_plan(plan, structure, legacy_alignment=alignment)
        self.assertTrue(checked["valid"])
        self.assertFalse([w for w in checked["warnings"] if w["code"] == "legacy_block_unmapped"])


class ValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.reused_structure = _structure("minimal_reused_figure")
        self.reused_plan = lp.build_default_plan(self.reused_structure)
        self.renamed_structure = _structure("minimal_renamed_reordered")
        self.renamed_plan = lp.build_default_plan(self.renamed_structure)
        self.compound_structure = _structure("minimal_maths_compound")
        self.compound_plan = lp.build_default_plan(self.compound_structure)

    def test_detects_reorder_and_renamed_order_swap(self) -> None:
        plan = copy.deepcopy(self.renamed_plan)
        target = plan["targets"][0]
        target["segments"] = list(reversed(target["segments"]))
        for index, segment in enumerate(target["segments"], 1):
            segment["order"] = index
            segment["title"] = f"Renamed title {index}"
        result = lp.validate_default_plan(plan, self.renamed_structure)
        self.assertFalse(result["valid"])
        self.assertTrue(_errors(result, "out_of_order"))
        self.assertTrue(all("segment_id" in e or "unit_id" in e for e in result["errors"]))
        # Swapping main units inside one segment is also detected.
        plan2 = copy.deepcopy(self.reused_plan)
        seg = _target_plan(plan2, "reused-figure")["segments"][1]
        seg["main_units"] = list(reversed(seg["main_units"]))
        result2 = lp.validate_default_plan(plan2, self.reused_structure)
        self.assertTrue(_errors(result2, "out_of_order"))

    def test_detects_duplicate_and_missing_units(self) -> None:
        units = _unit_map(self.renamed_structure)
        plan = copy.deepcopy(self.renamed_plan)
        target = plan["targets"][0]
        moved = target["segments"][0]["main_units"][0]
        target["segments"][1]["main_units"].append(moved)
        result = lp.validate_default_plan(plan, self.renamed_structure)
        self.assertTrue(_errors(result, "duplicate_main_unit"))
        # Removing a unit from all segments reports it as missing.
        plan2 = copy.deepcopy(self.renamed_plan)
        removed = plan2["targets"][0]["segments"][0]["main_units"].pop()
        result2 = lp.validate_default_plan(plan2, self.renamed_structure)
        missing = _errors(result2, "missing_unit")
        self.assertIn(removed, {e["unit_id"] for e in missing})
        self.assertTrue(all(e["target"] and e["unit_id"] for e in missing))
        # Removing an entire target reports its units as missing.
        plan3 = copy.deepcopy(self.renamed_plan)
        plan3["targets"] = plan3["targets"][1:]
        result3 = lp.validate_default_plan(plan3, self.renamed_structure)
        self.assertTrue(any(e["code"] == "missing_unit" and e["plan_target_present"] is False for e in result3["errors"]))
        self.assertTrue(units)  # keeps the fixture mapping explicit

    def test_detects_cross_target_and_unknown_target(self) -> None:
        units = _unit_map(self.renamed_structure)
        plan = copy.deepcopy(self.renamed_plan)
        second = plan["targets"][0]
        first_unit = plan["targets"][1]["segments"][0]["main_units"][0]
        second["segments"][0]["main_units"].append(first_unit)
        second["segments"][0]["main_units"].sort(key=lambda uid: units[uid]["order"])
        result = lp.validate_default_plan(plan, self.renamed_structure)
        self.assertTrue(_errors(result, "cross_target_unit"))
        # Renaming a target is not accepted as a new identity.
        plan2 = copy.deepcopy(self.renamed_plan)
        plan2["targets"][0]["target"] = "renamed-topic"
        result2 = lp.validate_default_plan(plan2, self.renamed_structure)
        self.assertTrue(_errors(result2, "unknown_target"))

    def test_detects_wrong_image_and_missing_asset(self) -> None:
        units = _unit_map(self.reused_structure)
        paragraph_id = next(
            uid for uid, unit in units.items()
            if unit["kind"] == "paragraph" and unit["target"] == "reused-figure"
        )
        plan = copy.deepcopy(self.reused_plan)
        segment = _target_plan(plan, "reused-figure")["segments"][1]
        segment["assets"][0]["unit_id"] = paragraph_id
        result = lp.validate_default_plan(plan, self.reused_structure)
        wrong = _errors(result, "wrong_image")
        self.assertTrue(any(e.get("reason") == "not_figure" for e in wrong))
        self.assertTrue(_errors(result, "missing_asset"))
        # Removing the asset entirely detects the missing figure asset.
        plan2 = copy.deepcopy(self.reused_plan)
        _target_plan(plan2, "reused-figure")["segments"][1]["assets"] = []
        result2 = lp.validate_default_plan(plan2, self.reused_structure)
        self.assertTrue(any(e["code"] == "missing_asset" and e["unit_id"] in units for e in result2["errors"]))
        # Unknown figure id is also a wrong image.
        plan3 = copy.deepcopy(self.reused_plan)
        _target_plan(plan3, "reused-figure")["segments"][1]["assets"][0]["unit_id"] = "missing-figure"
        result3 = lp.validate_default_plan(plan3, self.reused_structure)
        self.assertTrue(any(e["code"] == "wrong_image" and e.get("reason") == "unknown_unit" for e in result3["errors"]))

    def test_unavailable_figure_cannot_be_used_as_asset(self) -> None:
        html = """<!doctype html><html><body><main><section id="demo">
<h2>Demo</h2><p>One body paragraph.</p>
<figure><img src="missing.png"><figcaption>Broken figure</figcaption></figure>
</section></main></body></html>"""
        with tempfile.TemporaryDirectory() as tmp:
            structure = su.extract_source_units(html, path="demo.html", asset_root=tmp)
        self.assertTrue(any(d["code"] == "missing_image" for d in structure["diagnostics"]))
        plan = lp.build_default_plan(structure)
        self.assertTrue(lp.validate_default_plan(plan, structure)["valid"])
        figure_id = next(u["unit_id"] for u in structure["units"] if u["kind"] == "figure")
        self.assertEqual(next(u for u in structure["units"] if u["unit_id"] == figure_id)["role"], "resource")
        mutated = copy.deepcopy(plan)
        segment = mutated["targets"][0]["segments"][0]
        segment["assets"].append({"unit_id": figure_id, "kind": "image", "available": False})
        result = lp.validate_default_plan(mutated, structure)
        wrong = _errors(result, "wrong_image")
        self.assertTrue(any(e.get("reason") == "unavailable" for e in wrong))

    def test_detects_undisclosed_solution_reference(self) -> None:
        units = _unit_map(self.compound_structure)
        solution_id = next(
            uid for uid, unit in units.items()
            if unit["kind"] == "solution" and unit["visibility"] == "teacher"
        )
        plan = copy.deepcopy(self.compound_plan)
        segment = _target_plan(plan, "compound")["segments"][0]
        segment["main_units"].append(solution_id)
        result = lp.validate_default_plan(plan, self.compound_structure)
        self.assertTrue(any(e["code"] == "solution_reference" and e["unit_id"] == solution_id for e in result["errors"]))
        plan2 = copy.deepcopy(self.compound_plan)
        segment2 = _target_plan(plan2, "compound")["segments"][0]
        segment2["context_units"].append(solution_id)
        result2 = lp.validate_default_plan(plan2, self.compound_structure)
        self.assertTrue(any(e["code"] == "solution_reference" and e["unit_id"] == solution_id for e in result2["errors"]))

    def test_valid_plan_has_no_errors(self) -> None:
        for structure, plan in (
            (self.reused_structure, self.reused_plan),
            (self.renamed_structure, self.renamed_plan),
            (self.compound_structure, self.compound_plan),
        ):
            result = lp.validate_default_plan(plan, structure)
            self.assertTrue(result["valid"], result["errors"])
            self.assertEqual(result["errors"], [])


class DegradeAndFallbackTests(unittest.TestCase):
    def test_degraded_source_produces_degraded_plan_without_fabricating_units(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            degraded = su.read_source_structure(Path(tmp) / "absent.html", root=tmp)
        plan = lp.build_default_plan(degraded)
        self.assertEqual(plan["status"], "degraded")
        self.assertEqual(plan["reason"], "source_missing")
        self.assertEqual(plan["targets"], [])
        self.assertEqual(plan["diagnostics"][0]["code"], "source_missing")
        check = lp.validate_default_plan(plan, degraded)
        self.assertFalse(check["valid"])
        self.assertEqual(check["errors"][0]["code"], "structure_degraded")
        mismatch = su.read_source_structure(
            PHYSICS_SRC, root=ROOT, expected_sha256="0" * 64,
        )
        plan2 = lp.build_default_plan(mismatch)
        self.assertEqual(plan2["status"], "degraded")
        self.assertEqual(plan2["reason"], "source_digest_mismatch")

    def test_failed_grouping_falls_back_to_original_order_safely(self) -> None:
        structure = _structure("minimal_long_list")
        units = _unit_map(structure)
        original_teachable = [
            u["unit_id"] for u in structure["units"]
            if u["target"] == "long-procedure" and lp.is_teachable(u, units)
        ]

        def reversed_groups(_structure, _target, items):
            return [{"units": list(reversed(items)), "experiment_id": None, "kind": "normal"}]

        with patch.object(lp, "_group_units", side_effect=reversed_groups):
            plan = lp.build_default_plan(structure)
        self.assertEqual(plan["status"], "ok")
        self.assertTrue(any(d["code"] == "plan_fallback_original_order" for d in plan["diagnostics"]))
        target = _target_plan(plan, "long-procedure")
        main_ids = [uid for seg in target["segments"] for uid in seg["main_units"]]
        self.assertEqual(main_ids, original_teachable)
        check = lp.validate_default_plan(plan, structure)
        self.assertTrue(check["valid"], check["errors"])
        self.assertTrue(any(d["code"] == "post_fallback_valid" and d["valid"] for d in plan["diagnostics"]))


class ReadableDiffTests(unittest.TestCase):
    def test_diff_plans_reports_readable_changes(self) -> None:
        structure = _structure("minimal_renamed_reordered")
        baseline = lp.build_default_plan(structure)
        candidate = copy.deepcopy(baseline)
        target = candidate["targets"][0]
        target["segments"] = list(reversed(target["segments"]))
        for index, segment in enumerate(target["segments"], 1):
            segment["order"] = index
            segment["title"] = f"Renamed title {index}"
        lines = lp.diff_plans(baseline, candidate)
        text = "\n".join(lines)
        self.assertIn("title:", text)
        self.assertIn("main:", text)
        self.assertEqual(lp.diff_plans(baseline, baseline), ["(no differences)"])


if __name__ == "__main__":
    unittest.main()
