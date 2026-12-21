"""T7 Eval runner 测试：YAML schema、断言 DSL、指标聚合、CLI 与隔离。"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

from app.eval import (
    EvalCase,
    EvalCaseError,
    ExpectCheck,
    event_cost_rmb,
    evaluate_expectations,
    load_cases,
    main,
    run_cases,
    select_cases,
    summarize_results,
    summarize_trace_events,
)

ROOT = Path(__file__).resolve().parents[1]


def _valid_case(**overrides: Any) -> dict[str, Any]:
    case: dict[str, Any] = {
        "id": "valid_case",
        "name": "合法案例",
        "category": "test",
        "tags": ["offline"],
        "description": "用于 schema 校验测试",
        "mode": "offline",
        "scenario": "grader_numeric_multifield",
        "params": {},
        "expect": [
            {"check": "equals", "path": "correct.verdict", "value": 1},
        ],
    }
    case.update(overrides)
    return case


def _write_cases(directory: Path, cases: Any, filename: str = "cases.yaml") -> Path:
    path = directory / filename
    path.write_text(
        yaml.safe_dump(cases, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return path


def _make_case(checks: list[ExpectCheck]) -> EvalCase:
    return EvalCase(
        id="assert_case",
        name="断言",
        category="test",
        tags=("offline",),
        description="断言 DSL",
        mode="offline",
        scenario="grader_numeric_multifield",
        params={},
        expect=tuple(checks),
    )


def _run_cli(argv: list[str]) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


class CaseLoadingTest(unittest.TestCase):
    def test_default_cases_load_count_ids_and_metadata(self) -> None:
        cases = load_cases()
        ids = [case.id for case in cases]
        self.assertEqual(len(ids), len(set(ids)))
        offline = [case for case in cases if case.mode == "offline"]
        live = [case for case in cases if case.mode == "live"]
        self.assertGreaterEqual(len(offline), 20)
        self.assertLessEqual(len(offline), 40)
        self.assertEqual(len(offline), 33)
        self.assertEqual(len(live), 4)
        self.assertEqual(len(cases), 37)
        for case in cases:
            self.assertTrue(case.expect, case.id)
            self.assertTrue(case.tags, case.id)
            self.assertTrue(case.description, case.id)
            self.assertGreater(case.weight, 0)
        exercised = {case.failure_class for case in offline if case.failure_class}
        self.assertIn("retry", exercised)
        self.assertIn("timeout_fallback", exercised)
        self.assertIn("cost_cap", exercised)
        self.assertIn("tool_denied", exercised)

    def test_select_cases_filters_tags_ids_and_live(self) -> None:
        cases = load_cases()
        offline = select_cases(cases, live=False)
        self.assertEqual(len(offline), 33)
        self.assertTrue(all(case.mode == "offline" for case in offline))
        live_only = select_cases(cases, tags=["live"], live=True)
        self.assertEqual(len(live_only), 4)
        tool_cases = select_cases(cases, tags=["tool"], live=False)
        self.assertEqual(len(tool_cases), 6)
        self.assertTrue(all(case.scenario == "explain_tool_slice" for case in tool_cases))
        self.assertTrue(all(case.mode == "live" for case in live_only))
        self.assertEqual(select_cases(cases, tags=["live"], live=False), [])
        grading = select_cases(cases, tags=["grading"], live=False)
        self.assertEqual({case.id for case in grading}, {"grader_numeric_multifield", "grader_short_text_judge"})
        single = select_cases(cases, case_ids=["gateway_retry_succeeds"], live=False)
        self.assertEqual([case.id for case in single], ["gateway_retry_succeeds"])
        with self.assertRaises(EvalCaseError):
            select_cases(cases, case_ids=["does_not_exist"], live=False)

    def test_schema_validation_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            invalid_cases: dict[str, Any] = {}
            case = _valid_case()
            case.pop("id")
            invalid_cases["missing_id"] = case
            invalid_cases["unknown_field"] = _valid_case(typo_field=1)
            invalid_cases["unknown_scenario"] = _valid_case(scenario="not_a_scenario")
            invalid_cases["empty_expect"] = _valid_case(expect=[])
            invalid_cases["unknown_check"] = _valid_case(
                expect=[{"check": "wat", "path": "x", "value": 1}]
            )
            invalid_cases["missing_value"] = _valid_case(
                expect=[{"check": "equals", "path": "x"}]
            )
            invalid_cases["bad_mode"] = _valid_case(mode="weird")
            invalid_cases["live_mode_offline_scenario"] = _valid_case(mode="live")
            invalid_cases["offline_mode_live_scenario"] = _valid_case(
                mode="offline", scenario="live_explain_start"
            )
            invalid_cases["bad_weight"] = _valid_case(weight=0)
            invalid_cases["bad_failure_class"] = _valid_case(failure_class="oops")
            invalid_cases["bad_tags"] = _valid_case(tags="offline")
            invalid_cases["params_not_map"] = _valid_case(params=[1, 2])
            for name, invalid in invalid_cases.items():
                with self.subTest(name=name):
                    path = _write_cases(directory, [invalid], filename=f"{name}.yaml")
                    with self.assertRaises(EvalCaseError):
                        load_cases(str(path))

            bad_top = directory / "top.yaml"
            bad_top.write_text("id: not-a-list\n", encoding="utf-8")
            with self.assertRaises(EvalCaseError):
                load_cases(str(bad_top))

            duplicate = _valid_case(id="dup")
            dup_path = _write_cases(directory, [duplicate, duplicate], filename="dup.yaml")
            with self.assertRaises(EvalCaseError):
                load_cases(str(dup_path))

            missing = directory / "none.yaml"
            missing.write_text("[]\n", encoding="utf-8")
            with self.assertRaises(EvalCaseError):
                load_cases(str(missing))

            with self.assertRaises(EvalCaseError):
                load_cases(str(directory / "no-such-glob-*.yaml"))


class AssertionDslTest(unittest.TestCase):
    def test_checks_pass_and_fail_with_clear_messages(self) -> None:
        observation = {
            "verdict": 1,
            "flag": True,
            "score": 0.75,
            "text": "hello world",
            "items": [1, 2, 3],
            "mapping": {"a": 1},
            "nested": {"items": [{"name": "x"}]},
            "nothing": None,
        }
        passing = [
            ExpectCheck("equals", "verdict", 1),
            ExpectCheck("not_equals", "verdict", 2),
            ExpectCheck("is_true", "flag"),
            ExpectCheck("not_none", "verdict"),
            ExpectCheck("is_none", "nothing"),
            ExpectCheck("contains", "text", "world"),
            ExpectCheck("not_contains", "text", "nope"),
            ExpectCheck("contains", "items", 2),
            ExpectCheck("not_contains", "items", 9),
            ExpectCheck("contains", "mapping", "a"),
            ExpectCheck("in", "verdict", [0, 1]),
            ExpectCheck("not_in", "verdict", [2, 3]),
            ExpectCheck("gte", "score", 0.75),
            ExpectCheck("lte", "score", 0.75),
            ExpectCheck("gt", "score", 0.5),
            ExpectCheck("lt", "score", 1.0),
            ExpectCheck("len_equals", "items", 3),
            ExpectCheck("len_gte", "items", 2),
            ExpectCheck("len_lte", "items", 3),
            ExpectCheck("matches", "text", r"^hello\s+world$"),
            ExpectCheck("equals", "nested.items.0.name", "x"),
        ]
        self.assertEqual(evaluate_expectations(_make_case(passing), observation), [])

        failing = [
            ExpectCheck("equals", "flag", 1),
            ExpectCheck("equals", "verdict", True),
            ExpectCheck("is_false", "flag"),
            ExpectCheck("contains", "items", 99),
            ExpectCheck("not_contains", "text", "hello"),
            ExpectCheck("gte", "verdict", 2, label="数值不足"),
            ExpectCheck("matches", "text", r"^\d+$"),
            ExpectCheck("len_equals", "text", 3),
        ]
        failures = evaluate_expectations(_make_case(failing), observation)
        self.assertEqual(len(failures), len(failing))
        self.assertTrue(any("数值不足" in message for message in failures))
        self.assertTrue(all(message.startswith("expect[") for message in failures))
        # bool 不应当等于 int 1
        self.assertTrue(any("flag" in message for message in failures[:1]))

    def test_missing_path_is_assertion_failure(self) -> None:
        case = _make_case(
            [
                ExpectCheck("equals", "missing.key", 1, label="缺失路径"),
            ]
        )
        failures = evaluate_expectations(case, {"present": 1})
        self.assertEqual(len(failures), 1)
        self.assertIn("缺失路径", failures[0])
        self.assertIn("missing", failures[0])


class MetricsTest(unittest.TestCase):
    def test_trace_cost_prefers_cost_rmb_and_accepts_legacy_cost_usd(self) -> None:
        events = [
            {
                "type": "llm_call",
                "cost_rmb": 0.01,
                "cost_usd": 0.99,
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
            },
            {
                "type": "llm_call",
                "cost_usd": 0.02,
                "prompt_tokens": 1,
                "completion_tokens": 1,
                "total_tokens": 2,
            },
            {
                "type": "llm_call",
                "prompt_tokens": 2,
                "completion_tokens": 2,
            },
            {"type": "other", "cost_rmb": 5.0},
        ]
        trace = summarize_trace_events(events)
        self.assertEqual(trace["llm_calls"], 3)
        self.assertAlmostEqual(trace["cost_rmb"], 0.03)
        self.assertFalse(trace["cost_known"])
        self.assertEqual(trace["cost_unknown_calls"], 1)
        self.assertEqual(trace["prompt_tokens"], 13)
        self.assertEqual(trace["completion_tokens"], 8)
        self.assertEqual(trace["total_tokens"], 17)
        self.assertEqual(event_cost_rmb({"cost_rmb": 0.2, "cost_usd": 0.9}), 0.2)
        self.assertEqual(event_cost_rmb({"cost_usd": 0.3}), 0.3)
        self.assertIsNone(event_cost_rmb({"type": "llm_call"}))

        empty = summarize_trace_events([])
        self.assertEqual(empty["llm_calls"], 0)
        self.assertEqual(empty["cost_rmb"], 0.0)
        self.assertTrue(empty["cost_known"])

    def test_summarize_results_pass_rate_cost_latency_failure_classes(self) -> None:
        results = [
            {
                "id": "a",
                "category": "cat1",
                "status": "pass",
                "weight": 1.0,
                "latency_ms": 10.0,
                "cost_rmb": 0.01,
                "cost_known": True,
                "cost_unknown_calls": 0,
                "llm_calls": 1,
                "prompt_tokens": 4,
                "completion_tokens": 2,
                "total_tokens": 6,
                "checks_total": 3,
                "exercises_failure_class": "retry",
            },
            {
                "id": "b",
                "category": "cat1",
                "status": "fail",
                "failure_class": "assertion",
                "weight": 2.0,
                "latency_ms": 20.0,
                "cost_rmb": 0.0,
                "cost_known": False,
                "cost_unknown_calls": 1,
                "llm_calls": 1,
                "prompt_tokens": 1,
                "completion_tokens": 1,
                "total_tokens": 2,
                "checks_total": 4,
                "exercises_failure_class": "retry",
            },
            {
                "id": "c",
                "category": "cat2",
                "status": "pass",
                "weight": 1.0,
                "latency_ms": 30.0,
                "cost_rmb": 0.02,
                "cost_known": True,
                "cost_unknown_calls": 0,
                "llm_calls": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "checks_total": 5,
                "exercises_failure_class": "cost_cap",
            },
        ]
        summary = summarize_results(results)
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["passed"], 2)
        self.assertEqual(summary["failed"], 1)
        self.assertAlmostEqual(summary["pass_rate"], 2 / 3)
        self.assertAlmostEqual(summary["weighted_pass_rate"], 0.5)
        self.assertEqual(summary["assertions_checked"], 12)
        self.assertEqual(summary["failure_classes"], {"assertion": 1})
        self.assertEqual(summary["latency_ms"]["total"], 60.0)
        self.assertEqual(summary["latency_ms"]["avg"], 20.0)
        self.assertEqual(summary["latency_ms"]["max"], 30.0)
        self.assertEqual(summary["latency_ms"]["p95"], 30.0)
        self.assertEqual(summary["cost_rmb"]["currency"], "RMB")
        self.assertAlmostEqual(summary["cost_rmb"]["total"], 0.03)
        self.assertAlmostEqual(summary["cost_rmb"]["avg_per_case"], 0.015)
        self.assertEqual(summary["cost_rmb"]["known_cases"], 2)
        self.assertEqual(summary["cost_rmb"]["unknown_cases"], 1)
        self.assertEqual(summary["cost_rmb"]["calls"], 2)
        self.assertEqual(summary["cost_rmb"]["unknown_calls"], 1)
        self.assertEqual(summary["failure_class_coverage"]["retry"], {"total": 2, "passed": 1, "failed": 1})
        self.assertEqual(summary["failure_class_coverage"]["cost_cap"], {"total": 1, "passed": 1, "failed": 0})
        self.assertEqual(summary["by_category"]["cat1"], {"total": 2, "passed": 1, "failed": 1})
        self.assertEqual(summary["by_category"]["cat2"], {"total": 1, "passed": 1, "failed": 0})
        self.assertEqual(summary["tool_slice"]["cases"], 0)

    def test_summarize_results_tool_slice_metrics(self) -> None:
        results = [
            {
                "id": "tool_ok",
                "category": "tool_slice",
                "status": "pass",
                "tool_slice_case": True,
                "tool_selection_correct": True,
                "grounded": True,
                "ungrounded_detected": False,
                "fallback_used": False,
                "steps": 1,
                "tool_calls_requested": 0,
                "tool_denied_count": 0,
                "tool_error_count": 0,
            },
            {
                "id": "tool_fallback",
                "category": "tool_slice",
                "status": "pass",
                "tool_slice_case": True,
                "tool_selection_correct": False,
                "grounded": True,
                "ungrounded_detected": True,
                "fallback_used": True,
                "steps": 2,
                "tool_calls_requested": 1,
                "tool_denied_count": 1,
                "tool_error_count": 0,
            },
        ]
        tool = summarize_results(results)["tool_slice"]
        self.assertEqual(tool["cases"], 2)
        self.assertAlmostEqual(tool["tool_selection_accuracy"], 0.5)
        self.assertAlmostEqual(tool["groundedness_rate"], 1.0)
        self.assertAlmostEqual(tool["model_groundedness_rate"], 0.5)
        self.assertAlmostEqual(tool["fallback_rate"], 0.5)
        self.assertAlmostEqual(tool["steps_avg"], 1.5)
        self.assertEqual(tool["steps_max"], 2)
        self.assertEqual(tool["max_steps"], 2)
        self.assertEqual(tool["tool_calls_total"], 1)
        self.assertEqual(tool["tool_denied_total"], 1)
        self.assertEqual(tool["ungrounded_detected_count"], 1)


class RunnerCliTest(unittest.TestCase):
    def test_run_subset_via_run_cases(self) -> None:
        cases = {case.id: case for case in load_cases()}
        selected = [
            cases["grader_numeric_multifield"],
            cases["gateway_retry_succeeds"],
        ]
        payload = run_cases(selected)
        self.assertEqual(payload["currency"], "RMB")
        self.assertEqual(payload["summary"]["total"], 2)
        self.assertEqual(payload["summary"]["passed"], 2)
        self.assertEqual(payload["summary"]["failed"], 0)
        self.assertEqual(payload["summary"]["pass_rate"], 1.0)
        by_id = {row["id"]: row for row in payload["results"]}
        self.assertEqual(by_id["grader_numeric_multifield"]["checks_total"], 14)
        self.assertEqual(by_id["gateway_retry_succeeds"]["llm_calls"], 2)
        self.assertAlmostEqual(by_id["gateway_retry_succeeds"]["cost_rmb"], 0.0002)
        self.assertFalse(by_id["gateway_retry_succeeds"]["cost_known"])
        self.assertGreater(payload["summary"]["cost_rmb"]["total"], 0)

    def test_cli_case_json_out_and_repeat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "nested" / "result.json"
            code, stdout, stderr = _run_cli(
                [
                    "--case",
                    "gateway_retry_succeeds",
                    "--json-out",
                    str(out_path),
                    "--repeat",
                    "2",
                ]
            )
            self.assertEqual(code, 0, stderr)
            self.assertIn("PASS", stdout)
            self.assertIn("cost_rmb", stdout)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(data["schema_version"], 1)
            self.assertEqual(data["currency"], "RMB")
            self.assertEqual(data["mode"], "offline")
            self.assertEqual(data["summary"]["total"], 2)
            self.assertEqual(data["summary"]["passed"], 2)
            self.assertEqual([row["repeat"] for row in data["results"]], [0, 1])
            self.assertEqual(data["summary"]["cost_rmb"]["currency"], "RMB")
            self.assertAlmostEqual(data["summary"]["cost_rmb"]["total"], 0.0004)

    def test_cli_failure_exit_code_and_failure_class(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            failing = _valid_case(
                id="failing_assertion",
                expect=[{"check": "equals", "path": "correct.verdict", "value": 9}],
            )
            path = _write_cases(directory, [failing], filename="failing.yaml")
            out_path = directory / "fail.json"
            code, stdout, _stderr = _run_cli(
                ["--cases", str(path), "--json-out", str(out_path)]
            )
            self.assertEqual(code, 1)
            self.assertIn("FAIL", stdout)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(data["summary"]["failed"], 1)
            self.assertEqual(data["summary"]["pass_rate"], 0.0)
            self.assertEqual(data["summary"]["failure_classes"], {"assertion": 1})
            result = data["results"][0]
            self.assertEqual(result["status"], "fail")
            self.assertEqual(result["failure_class"], "assertion")
            self.assertIn("expect[0]", result["failure_detail"])
            self.assertEqual(result["checks_passed"], 0)

            broken_scenario = _valid_case(
                id="scenario_error_case",
                scenario="followup_entry",
                params={"entry": "bogus"},
                expect=[{"check": "equals", "path": "entry", "value": "bogus"}],
            )
            path2 = _write_cases(directory, [broken_scenario], filename="scenario_err.yaml")
            out2 = directory / "scenario_err.json"
            code2, _stdout2, _stderr2 = _run_cli(
                ["--cases", str(path2), "--json-out", str(out2)]
            )
            self.assertEqual(code2, 1)
            data2 = json.loads(out2.read_text(encoding="utf-8"))
            self.assertEqual(data2["summary"]["failure_classes"], {"scenario_error": 1})
            self.assertEqual(data2["results"][0]["failure_class"], "scenario_error")

    def test_cli_unknown_scenario_and_live_without_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = _write_cases(
                Path(tmp),
                [_valid_case(id="unknown_scenario", scenario="does_not_exist")],
                filename="unknown.yaml",
            )
            code, _stdout, stderr = _run_cli(["--cases", str(path)])
            self.assertEqual(code, 2)
            self.assertIn("未知 scenario", stderr)

        code_live, _stdout_live, stderr_live = _run_cli(["--case", "live_explain_start"])
        self.assertEqual(code_live, 2)
        self.assertIn("--live", stderr_live)

        code_tag, _stdout_tag, stderr_tag = _run_cli(["--tag", "live"])
        self.assertEqual(code_tag, 2)
        self.assertIn("--live", stderr_tag)

    def test_no_tracked_db_mutation(self) -> None:
        data_dir = ROOT / "data"
        tracked = sorted(data_dir.glob("*.sqlite"))
        self.assertTrue(tracked)
        before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in tracked}
        names_before = sorted(path.name for path in data_dir.iterdir() if path.is_file())
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "mutation.json"
            code, _stdout, stderr = _run_cli(
                [
                    "--case",
                    "heat_first_correct_asks_second_practice",
                    "--case",
                    "new_lesson_new_thread_and_checkpoint_continuity",
                    "--case",
                    "checkpoint_resume_sqlite_same_thread",
                    "--json-out",
                    str(out_path),
                ]
            )
            self.assertEqual(code, 0, stderr)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(data["summary"]["passed"], 3)
        after = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in tracked}
        names_after = sorted(path.name for path in data_dir.iterdir() if path.is_file())
        self.assertEqual(before, after)
        self.assertEqual(names_before, names_after)

    def test_default_offline_all_cases_pass(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "all.json"
            code, stdout, stderr = _run_cli(["--json-out", str(out_path)])
            self.assertEqual(code, 0, stderr)
            self.assertEqual(stdout.count("PASS"), 33)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(data["currency"], "RMB")
            summary = data["summary"]
            self.assertEqual(summary["total"], 33)
            self.assertEqual(summary["passed"], 33)
            self.assertEqual(summary["failed"], 0)
            self.assertEqual(summary["pass_rate"], 1.0)
            self.assertEqual(summary["failure_classes"], {})
            self.assertGreaterEqual(summary["assertions_checked"], 380)
            self.assertEqual(
                summary["cost_rmb"]["known_cases"] + summary["cost_rmb"]["unknown_cases"],
                33,
            )
            self.assertGreater(summary["cost_rmb"]["total"], 0)
            self.assertGreater(summary["latency_ms"]["avg"], 0)
            self.assertIn("retry", summary["failure_class_coverage"])
            self.assertIn("timeout_fallback", summary["failure_class_coverage"])
            self.assertIn("cost_cap", summary["failure_class_coverage"])
            self.assertEqual(
                summary["failure_class_coverage"]["tool_denied"],
                {"total": 2, "passed": 2, "failed": 0},
            )
            tool = summary["tool_slice"]
            self.assertEqual(tool["cases"], 6)
            self.assertAlmostEqual(tool["tool_selection_accuracy"], 1.0)
            self.assertAlmostEqual(tool["groundedness_rate"], 1.0)
            self.assertAlmostEqual(tool["model_groundedness_rate"], 5 / 6, places=4)
            self.assertAlmostEqual(tool["fallback_rate"], 4 / 6, places=4)
            self.assertEqual(tool["steps_max"], 2)
            self.assertAlmostEqual(tool["steps_avg"], round(11 / 6, 3))
            self.assertEqual(tool["tool_calls_total"], 5)
            self.assertEqual(tool["tool_denied_total"], 1)
            self.assertEqual(tool["tool_error_total"], 2)
            self.assertEqual(tool["ungrounded_detected_count"], 1)
            for row in data["results"]:
                self.assertEqual(row["status"], "pass", row["id"])
                self.assertEqual(row["mode"], "offline")
                self.assertGreater(row["checks_total"], 0)


if __name__ == "__main__":
    unittest.main()
