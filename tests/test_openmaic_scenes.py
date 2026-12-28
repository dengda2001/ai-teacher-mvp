"""MAIC-03 标准场景生成与校验测试。

覆盖：T43 固定计划 → 同一 KPInput 契约 → 物理/数学原生场景计划；
目标存在性、四类 widget action、reveal 顺序、5s/300ms 播放策略；
失败定位到 segment 并回退上一 validated 版本；不出现课程 Demo ID。
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from typing import Any

import app.lesson_plan as lp
import app.openmaic_scenes as scenes
import app.source_units as su

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/openmaic_scenes"
PHYSICS_SRC = ROOT / "data/source/ch23.html"
MATHS_SRC = ROOT / "data/source/new-book/Maths/3. length_area_volume.html"
DEMO_IDS = ("stage-SZGeo8sTmuPI", "stage-hhTIDzYony6b")


def _plan(src: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    structure = su.read_source_structure(src, root=ROOT)
    return structure, lp.build_default_plan(structure)


def _kp_input(
    src: Path,
    target: str,
    annotations_file: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    structure, plan = _plan(src)
    annotations = scenes.load_annotations(FIXTURES / annotations_file)
    kp_input = scenes.build_kp_input_from_t43_plan(
        plan, structure, target, annotations
    )
    return kp_input, annotations


def _codes(diagnostics: list[dict[str, Any]]) -> set[str]:
    return {d["code"] for d in diagnostics}


class OpenmaicSceneGenerationTest(unittest.TestCase):
    def _generate_both(self):
        physics_input, _ = _kp_input(
            PHYSICS_SRC, "heat", "physics_heat.annotations.json"
        )
        maths_input, _ = _kp_input(
            MATHS_SRC, "circles", "maths_circles.annotations.json"
        )
        return (
            physics_input,
            scenes.generate_scene_plans(physics_input),
            maths_input,
            scenes.generate_scene_plans(maths_input),
        )

    def test_physics_and_maths_generate_validated_plans_from_same_contract(self):
        physics_input, physics_result, maths_input, maths_result = (
            self._generate_both()
        )
        self.assertEqual(
            scenes.validate_kp_input(physics_input),
            [],
        )
        self.assertEqual(
            scenes.validate_kp_input(maths_input),
            [],
        )
        for result, target, expected_count in (
            (physics_result, "heat", 2),
            (maths_result, "circles", 10),
        ):
            self.assertTrue(result["ok"], result["rejected"])
            self.assertEqual(result["rejected"], [])
            self.assertEqual(result["target"], target)
            self.assertEqual(len(result["plans"]), expected_count)
            self.assertIn(
                f":{scenes.SCHEMA}:{target}:1", result["idempotency_key"]
            )
            types = set()
            for index, plan in enumerate(result["plans"], start=1):
                self.assertEqual(plan["status"], "validated")
                self.assertEqual(plan["schema"], scenes.SCHEMA)
                self.assertEqual(plan["rules_version"], scenes.RULES_VERSION)
                self.assertEqual(plan["upstream_snapshot"], scenes.UPSTREAM_SNAPSHOT)
                self.assertEqual(plan["segment_index"], index)
                self.assertEqual(plan["segment_total"], expected_count)
                self.assertIn(plan["target"], plan["idempotency_key"])
                self.assertIn(plan["segment_id"], plan["idempotency_key"])
                self.assertEqual(scenes.validate_scene_plan(plan), [])
                self.assertEqual(
                    plan["playback_policy"],
                    {
                        "effect_auto_clear_ms": 5000,
                        "clear_on_scene_change": True,
                        "widget_state_buffer_ms": 300,
                        "resume_at_action_boundary": True,
                    },
                )
                self.assertEqual(plan["scene_version"], 1)
                evidence = plan["evidence"]
                self.assertTrue(evidence["sourceRefs"])
                self.assertTrue(evidence["relations"])
                self.assertTrue(evidence["prediction"]["prompt"])
                self.assertTrue(evidence["prediction"]["expected"])
                self.assertTrue(evidence["feedback"]["rule"])
                self.assertTrue(evidence["action"])
                for ref in evidence["sourceRefs"]:
                    self.assertTrue(ref["path"])
                    self.assertTrue(ref["sha256"])
                types.add(plan["scene_type"])
                self.assertTrue(plan["scene"]["id"].startswith("scene_"))
                self.assertTrue(plan["scene"]["stageId"].startswith("stage_"))
                for action in plan["scene"]["actions"]:
                    if plan["scene_type"] == "slide":
                        self.assertNotIn(action["type"], scenes.WIDGET_ACTIONS)
                    else:
                        self.assertIn(
                            action["type"], scenes.WIDGET_ACTIONS | {"speech"}
                        )
            self.assertIn("slide", types)
            self.assertIn("interactive", types)

        # 互动段覆盖四类 widget action 与隐藏目标先 reveal 后 highlight/annotation。
        physics_interactive = next(
            p for p in physics_result["plans"] if p["scene_type"] == "interactive"
        )
        maths_interactive = next(
            p for p in maths_result["plans"] if p["scene_type"] == "interactive"
        )
        for plan in (physics_interactive, maths_interactive):
            action_types = [a["type"] for a in plan["scene"]["actions"]]
            for widget_action in scenes.WIDGET_ACTIONS:
                self.assertIn(widget_action, action_types)
            hidden = plan["evidence"]["action"]["hiddenTargets"]
            self.assertTrue(hidden)
            target = hidden[0]
            reveal_index = next(
                i
                for i, action in enumerate(plan["scene"]["actions"])
                if action["type"] == "widget_reveal" and action["target"] == target
            )
            highlight_index = next(
                i
                for i, action in enumerate(plan["scene"]["actions"])
                if action["type"] == "widget_highlight" and action["target"] == target
            )
            self.assertLess(reveal_index, highlight_index)

        # 结果不含课程专属 Demo ID；同输入同 revision 幂等；新 revision 换 ID/键。
        payload = json.dumps(
            [physics_result["plans"], maths_result["plans"]], ensure_ascii=False
        )
        for demo_id in DEMO_IDS:
            self.assertNotIn(demo_id, payload)
        again = scenes.generate_scene_plans(physics_input)
        self.assertEqual(again, physics_result)
        revision_two = scenes.generate_scene_plans(physics_input, revision=2)
        self.assertTrue(revision_two["ok"])
        self.assertNotEqual(
            revision_two["plans"][0]["scene"]["id"],
            physics_result["plans"][0]["scene"]["id"],
        )
        self.assertNotEqual(
            revision_two["plans"][0]["idempotency_key"],
            physics_result["plans"][0]["idempotency_key"],
        )

        # 播放/切页/暂停恢复纯状态自动检查通过。
        for result in (physics_result, maths_result):
            self.assertEqual(
                scenes.validate_playback_sequence(result["plans"]), []
            )
            first = result["plans"][0]
            resumed = scenes.resume_from_breakpoint(first, 2)
            self.assertEqual(resumed["scene_id"], first["scene"]["id"])
            self.assertEqual(resumed["scene_version"], 1)
            self.assertEqual(
                resumed["remaining_actions"],
                first["scene"]["actions"][2:],
            )
            with self.assertRaises(ValueError):
                scenes.resume_from_breakpoint(first, len(first["scene"]["actions"]))
            with self.assertRaises(ValueError):
                scenes.resume_from_breakpoint(first, -1)

        # 默认互动动作生成路径（未显式给 actions）也要通过四类动作与 reveal 校验。
        _, annotations = _kp_input(
            MATHS_SRC, "circles", "maths_circles.annotations.json"
        )
        default_input, _ = _kp_input(
            MATHS_SRC, "circles", "maths_circles.annotations.json"
        )
        for segment in default_input["segments"]:
            if segment["segment_id"] == "circles:seg:4":
                segment["interactive"].pop("actions")
        result = scenes.generate_scene_plans(default_input)
        self.assertTrue(result["ok"], result["rejected"])
        interactive = next(
            p for p in result["plans"] if p["scene_type"] == "interactive"
        )
        action_types = [a["type"] for a in interactive["scene"]["actions"]]
        for widget_action in scenes.WIDGET_ACTIONS:
            self.assertIn(widget_action, action_types)
        self.assertTrue(annotations["segments"]["circles:seg:4"]["interactive"]["actions"])

    def test_t43_fixtures_match_real_plan_segments(self):
        for src, target, annotations_file in (
            (PHYSICS_SRC, "heat", "physics_heat.annotations.json"),
            (MATHS_SRC, "circles", "maths_circles.annotations.json"),
        ):
            structure, plan = _plan(src)
            annotations = scenes.load_annotations(FIXTURES / annotations_file)
            kp_input = scenes.build_kp_input_from_t43_plan(
                plan, structure, target, annotations
            )
            self.assertEqual(kp_input["schema"], scenes.SCHEMA)
            self.assertEqual(
                kp_input["t43_plan"],
                {"schema": "source-plan-v1", "rules_version": "default-plan-v1"},
            )
            self.assertEqual(kp_input["source"], plan["source"])
            entry = next(t for t in plan["targets"] if t["target"] == target)
            plan_segments = [s["segment_id"] for s in entry["segments"]]
            self.assertEqual(
                [s["segment_id"] for s in kp_input["segments"]], plan_segments
            )
            self.assertEqual(
                set(annotations["segments"]), set(plan_segments)
            )
            for segment in kp_input["segments"]:
                self.assertTrue(segment["sourceRefs"])
                for ref in segment["sourceRefs"]:
                    self.assertEqual(ref["sha256"], plan["source"]["sha256"])
            with self.assertRaises(ValueError):
                scenes.build_kp_input_from_t43_plan(
                    {**plan, "status": "invalid"}, structure, target, annotations
                )
            with self.assertRaises(ValueError):
                scenes.build_kp_input_from_t43_plan(
                    plan, structure, "not-a-target", annotations
                )

    def test_input_validation_localizes_segment_errors(self):
        valid, _ = _kp_input(PHYSICS_SRC, "heat", "physics_heat.annotations.json")

        missing_relation = copy.deepcopy(valid)
        missing_relation["segments"][0]["relations"] = []
        diagnostics = scenes.validate_kp_input(missing_relation)
        self.assertIn("RELATION_INVALID", _codes(diagnostics))
        self.assertTrue(
            all(
                d["segment_id"] == "heat:seg:1"
                for d in diagnostics
                if d["code"] == "RELATION_INVALID"
            )
        )
        result = scenes.generate_scene_plans(missing_relation)
        self.assertFalse(result["ok"])
        self.assertEqual(
            [r["segment_id"] for r in result["rejected"]], ["heat:seg:1"]
        )
        self.assertEqual(
            [p["segment_id"] for p in result["plans"]], ["heat:seg:2"]
        )

        missing_source = copy.deepcopy(valid)
        missing_source["segments"][0]["sourceRefs"] = []
        self.assertIn(
            "SOURCE_MISSING", _codes(scenes.validate_kp_input(missing_source))
        )

        slide_with_interactive = copy.deepcopy(valid)
        slide_with_interactive["segments"][0]["interactive"] = copy.deepcopy(
            slide_with_interactive["segments"][1]["interactive"]
        )
        self.assertIn(
            "UNEXPECTED_INTERACTIVE",
            _codes(scenes.validate_kp_input(slide_with_interactive)),
        )

        bad_target = copy.deepcopy(valid)
        bad_target["segments"][1]["interactive"]["html"] = bad_target["segments"][1][
            "interactive"
        ]["html"].replace('id="power-display"', 'id="other-display"')
        diagnostics = scenes.validate_kp_input(bad_target)
        self.assertIn("WIDGET_TARGET_MISSING", _codes(diagnostics))
        self.assertTrue(
            all(
                d["segment_id"] == "heat:seg:2"
                for d in diagnostics
                if d["code"] == "WIDGET_TARGET_MISSING"
            )
        )

        bad_variable = copy.deepcopy(valid)
        bad_variable["segments"][1]["interactive"]["variables"][0]["default"] = 99
        self.assertIn(
            "VARIABLE_INVALID", _codes(scenes.validate_kp_input(bad_variable))
        )
        bad_constraint = copy.deepcopy(valid)
        bad_constraint["segments"][1]["interactive"]["constraints"] = []
        self.assertIn(
            "CONSTRAINT_INVALID", _codes(scenes.validate_kp_input(bad_constraint))
        )

    def test_validator_blocks_wrong_actions_and_reveal_order(self):
        physics_input, _ = _kp_input(
            PHYSICS_SRC, "heat", "physics_heat.annotations.json"
        )
        result = scenes.generate_scene_plans(physics_input)
        slide = next(p for p in result["plans"] if p["scene_type"] == "slide")
        interactive = next(
            p for p in result["plans"] if p["scene_type"] == "interactive"
        )

        # slide: widget action 非法
        bad = copy.deepcopy(slide)
        bad["scene"]["actions"].append(
            {
                "id": "act_widget",
                "type": "widget_highlight",
                "target": "#current-slider",
            }
        )
        self.assertIn(
            "SLIDE_ACTION_NOT_ALLOWED",
            _codes(scenes.validate_scene_plan(bad)),
        )

        # slide: 目标元素不存在
        bad = copy.deepcopy(slide)
        bad["scene"]["actions"][0]["elementId"] = "text_missing"
        self.assertIn(
            "SLIDE_TARGET_MISSING", _codes(scenes.validate_scene_plan(bad))
        )

        # slide: 先动作后讲被破坏（spotlight 后不是 speech）
        bad = copy.deepcopy(slide)
        bad["scene"]["actions"][0], bad["scene"]["actions"][1] = (
            bad["scene"]["actions"][1],
            bad["scene"]["actions"][0],
        )
        self.assertIn(
            "SLIDE_ACTION_ORDER", _codes(scenes.validate_scene_plan(bad))
        )

        # slide: laser 后必须是短讲
        bad = copy.deepcopy(slide)
        laser_index = next(
            i for i, a in enumerate(bad["scene"]["actions"]) if a["type"] == "laser"
        )
        bad["scene"]["actions"][laser_index + 1]["text"] = "很长" * 100
        self.assertIn(
            "SLIDE_LASER_TOO_LONG", _codes(scenes.validate_scene_plan(bad))
        )

        # interactive: 只允许四类 widget + speech
        bad = copy.deepcopy(interactive)
        bad["scene"]["actions"][0] = {
            "id": "act_bad",
            "type": "spotlight",
            "elementId": "text_title",
        }
        self.assertIn(
            "WIDGET_ACTION_NOT_ALLOWED",
            _codes(scenes.validate_scene_plan(bad)),
        )

        # interactive: 隐藏目标必须先 reveal 再 highlight
        bad = copy.deepcopy(interactive)
        actions = bad["scene"]["actions"]
        reveal_index = next(
            i for i, a in enumerate(actions) if a["type"] == "widget_reveal"
        )
        highlight_index = next(
            i for i, a in enumerate(actions) if a["type"] == "widget_highlight" and a["target"] == "#power-formula"
        )
        actions[reveal_index], actions[highlight_index] = (
            actions[highlight_index],
            actions[reveal_index],
        )
        self.assertIn(
            "WIDGET_REVEAL_ORDER", _codes(scenes.validate_scene_plan(bad))
        )

        # interactive: 未声明目标 / 状态越界或未知变量
        bad = copy.deepcopy(interactive)
        bad["scene"]["actions"][1]["target"] = "#unknown-target"
        self.assertIn(
            "WIDGET_TARGET_MISSING", _codes(scenes.validate_scene_plan(bad))
        )
        bad = copy.deepcopy(interactive)
        set_index = next(
            i
            for i, a in enumerate(bad["scene"]["actions"])
            if a["type"] == "widget_setState"
        )
        bad["scene"]["actions"][set_index]["state"]["current_a"] = 99
        self.assertIn(
            "WIDGET_STATE_INVALID", _codes(scenes.validate_scene_plan(bad))
        )
        bad = copy.deepcopy(interactive)
        bad["scene"]["actions"][set_index]["state"]["unknown_var"] = 1
        self.assertIn(
            "WIDGET_STATE_INVALID", _codes(scenes.validate_scene_plan(bad))
        )

        # 播放策略/版本/证据检查
        bad = copy.deepcopy(slide)
        bad["playback_policy"]["effect_auto_clear_ms"] = 1000
        self.assertIn(
            "SCENE_DSL_INVALID", _codes(scenes.validate_scene_plan(bad))
        )
        bad = copy.deepcopy(slide)
        bad["upstream_snapshot"] = "other"
        self.assertIn(
            "VERSION_MISMATCH", _codes(scenes.validate_scene_plan(bad))
        )
        bad = copy.deepcopy(slide)
        bad["evidence"]["relations"] = []
        self.assertIn(
            "RELATION_INVALID", _codes(scenes.validate_scene_plan(bad))
        )

        # 生成阶段同样能阻断非法互动目标，不发布未验证计划
        bad_input = copy.deepcopy(physics_input)
        bad_input["segments"][1]["interactive"]["actions"][1]["target"] = "#missing"
        bad_result = scenes.generate_scene_plans(bad_input)
        self.assertFalse(bad_result["ok"])
        self.assertEqual(
            [r["segment_id"] for r in bad_result["rejected"]], ["heat:seg:2"]
        )
        self.assertTrue(
            any(
                d["code"] in ("WIDGET_TARGET_MISSING", "WIDGET_REVEAL_ORDER")
                for d in bad_result["rejected"][0]["diagnostics"]
            )
        )
        self.assertEqual(
            [p["segment_id"] for p in bad_result["plans"]], ["heat:seg:1"]
        )

    def test_failure_falls_back_to_previous_validated_revision(self):
        valid_input, _ = _kp_input(
            PHYSICS_SRC, "heat", "physics_heat.annotations.json"
        )
        rev1 = scenes.generate_scene_plans(valid_input, revision=1)
        self.assertTrue(rev1["ok"])
        rev1_snapshot = copy.deepcopy(rev1["plans"])
        input_snapshot = copy.deepcopy(valid_input)

        broken = copy.deepcopy(valid_input)
        broken["segments"][1]["interactive"]["html"] = broken["segments"][1][
            "interactive"
        ]["html"].replace('id="power-display"', 'id="removed-target"')
        rev2 = scenes.generate_scene_plans(
            broken, revision=2, previous=rev1["plans"]
        )
        self.assertFalse(rev2["ok"])
        self.assertEqual(
            [r["segment_id"] for r in rev2["rejected"]], ["heat:seg:2"]
        )
        rejected_codes = _codes(rev2["rejected"][0]["diagnostics"])
        self.assertIn("WIDGET_TARGET_MISSING", rejected_codes)
        by_segment = {p["segment_id"]: p for p in rev2["plans"]}
        self.assertEqual(set(by_segment), {"heat:seg:1", "heat:seg:2"})
        # 成功段落使用新 revision；失败段落回退上一 validated 版本。
        self.assertEqual(by_segment["heat:seg:1"]["revision"], 2)
        self.assertEqual(by_segment["heat:seg:2"], rev1["plans"][1])
        self.assertEqual(by_segment["heat:seg:2"]["revision"], 1)
        self.assertEqual(
            rev2["fallbacks"],
            [
                {
                    "segment_id": "heat:seg:2",
                    "from_revision": 1,
                    "diagnostic_codes": sorted(rejected_codes),
                }
            ],
        )
        # 没有上一版本时，失败段落不出现在 plans 中。
        no_previous = scenes.generate_scene_plans(broken, revision=2)
        self.assertFalse(no_previous["ok"])
        self.assertEqual(
            [p["segment_id"] for p in no_previous["plans"]], ["heat:seg:1"]
        )
        # 生成过程不修改输入或上一版本快照。
        self.assertEqual(valid_input, input_snapshot)
        self.assertEqual(rev1["plans"], rev1_snapshot)


if __name__ == "__main__":
    unittest.main()
