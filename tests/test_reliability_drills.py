"""T8 可靠性演练测试：kill→resume、LLM timeout→fallback、cost cap。"""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from scripts import reliability_drills as drills


class ReliabilityDrillsTest(unittest.TestCase):
    def test_timeout_drill_degrades_planner_explain_grader_hint(self) -> None:
        result = drills.drill_timeout_fallback()
        self.assertTrue(result["passed"])
        self.assertEqual(result["name"], "timeout")
        metrics = result["metrics"]
        self.assertEqual(metrics["fallback_success"], "4/4")
        self.assertEqual(
            metrics["checks"],
            {"explain": True, "planner": True, "grader": True, "hint": True},
        )
        self.assertEqual(metrics["unhandled_errors"], 0)
        self.assertEqual(metrics["retries_per_call"], 1)
        self.assertEqual(metrics["attempts_per_call"], 2)
        self.assertEqual(metrics["provider_calls"], {"complete": 6, "stream": 2})
        self.assertEqual(
            metrics["trace_error_counts"],
            {"explain_plan": 2, "explain": 2, "judge": 2, "hint": 2},
        )
        self.assertEqual(len(metrics["trace_error_events"]), 8)
        for event in metrics["trace_error_events"]:
            self.assertEqual(event["type"], "llm_call")
            self.assertEqual(event["error"], "timeout")
            self.assertTrue(event["retryable"])
        self.assertIn("我们先梳理", metrics["explain_fallback_text"])
        self.assertEqual(metrics["grader_verdict"], 2)
        self.assertIn("timeout", metrics["grader_detail"])
        self.assertTrue(metrics["hint_fallback_text"])
        self.assertEqual(metrics["planner_fallback_block_coverage"], "7/7")
        self.assertGreaterEqual(metrics["planner_fallback_segments"], 1)
        self.assertIn("fallback 成功 4/4", result["number"])
        self.assertGreaterEqual(metrics["wall_ms"], 0)

    def test_cost_cap_drill_blocks_at_cap_and_falls_back(self) -> None:
        result = drills.drill_cost_cap()
        self.assertTrue(result["passed"])
        self.assertEqual(result["name"], "cost_cap")
        metrics = result["metrics"]
        self.assertEqual(metrics["cap_rmb"], 0.01)
        self.assertEqual(metrics["calls_allowed"], 3)
        self.assertEqual(metrics["blocked_at_call"], 4)
        self.assertAlmostEqual(metrics["spent_rmb"], 0.012, places=9)
        self.assertAlmostEqual(metrics["remaining_rmb"], 0.0, places=9)
        self.assertEqual(metrics["provider_complete_calls"], 3)
        self.assertEqual(metrics["provider_stream_calls"], 0)
        self.assertFalse(metrics["blocked_retryable"])
        self.assertIn("cost cap exceeded", metrics["blocked_error"])
        self.assertTrue(metrics["stream_blocked"])
        cap_events = metrics["cost_cap_exceeded_events"]
        self.assertEqual(len(cap_events), 2)
        self.assertEqual(cap_events[0]["type"], "cost_cap_exceeded")
        self.assertEqual(cap_events[0]["mode"], "complete")
        self.assertAlmostEqual(cap_events[0]["spent_rmb"], 0.012, places=9)
        self.assertAlmostEqual(cap_events[0]["cap_rmb"], 0.01, places=9)
        self.assertEqual(cap_events[1]["mode"], "stream")
        self.assertAlmostEqual(cap_events[1]["spent_rmb"], 0.012, places=9)

        env = metrics["env_override"]
        self.assertEqual(env["variable"], "LLM_MAX_COST_RMB")
        self.assertEqual(env["cap_rmb"], 0.004)
        self.assertEqual(env["hint_calls_allowed"], 1)
        self.assertTrue(env["blocked"])
        self.assertTrue(env["hint_fallback"])
        self.assertEqual(env["provider_complete_calls"], 1)
        self.assertEqual(len(env["cost_cap_exceeded_events"]), 2)

        integration = metrics["fallback_integration"]
        self.assertTrue(integration["planner_segments_from_llm"])
        self.assertEqual(integration["grader_verdict"], 2)
        self.assertIn("cost cap exceeded", integration["grader_detail"])
        self.assertTrue(integration["hint_fallback"])
        self.assertEqual(
            integration["cost_cap_exceeded_purposes"],
            ["explain", "judge", "hint"],
        )
        self.assertEqual(integration["provider_complete_calls"], 1)
        self.assertEqual(integration["provider_stream_calls"], 0)
        self.assertIn("我们先梳理", integration["explain_fallback_text"])
        self.assertNotIn("error", integration["api_turn_events"])
        self.assertIn("cap ¥0.0100", result["number"])
        self.assertGreaterEqual(metrics["wall_ms"], 0)

    def test_kill_resume_drill_with_real_subprocess(self) -> None:
        result = drills.drill_kill_resume()
        self.assertTrue(result["passed"])
        self.assertEqual(result["name"], "kill")
        metrics = result["metrics"]
        self.assertEqual(metrics["preserved_version"], 2)
        self.assertEqual(metrics["preserved_timeline_entries"], 1)
        self.assertEqual(metrics["preserved_prompt_kind"], "continue")
        self.assertIsNone(metrics["preserved_question_id"])
        self.assertTrue(metrics["last_timeline_text"])
        self.assertTrue(metrics["process_gone"])
        self.assertTrue(metrics["cookie_reused_without_relogin"])
        self.assertEqual(metrics["continued_version"], 3)
        self.assertEqual(metrics["continued_timeline_entries"], 2)
        self.assertEqual(metrics["continuation_action"], "continue")
        self.assertIn("turn_completed", metrics["continuation_events"])
        self.assertNotIn("error", metrics["continuation_events"])
        self.assertGreater(metrics["restart_ms"], 0)
        self.assertGreater(metrics["total_recovery_ms"], 0)
        self.assertIn("resume 成功 1/1", result["number"])

    def test_cli_only_cost_cap_and_json_out(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "nested" / "summary.json"
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = drills.main(
                    ["--only", "cost_cap", "--json-out", str(out_path)]
                )
            self.assertEqual(code, 0)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertTrue(data["ok"])
            self.assertEqual([d["name"] for d in data["drills"]], ["cost_cap"])
            self.assertTrue(data["drills"][0]["passed"])
            text = buffer.getvalue()
            self.assertIn("PASS", text)
            self.assertIn("数字", text)
            self.assertIn("cap ¥0.0100", text)

    def test_cli_failure_returns_nonzero_and_reports_error(self) -> None:
        def failing_drill() -> dict:
            raise RuntimeError("injected failure")

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "summary.json"
            buffer = io.StringIO()
            with patch.dict(drills.DRILLS, {"cost_cap": failing_drill}):
                with redirect_stdout(buffer):
                    code = drills.main(
                        ["--only", "cost_cap", "--json-out", str(out_path)]
                    )
            self.assertEqual(code, 1)
            data = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertFalse(data["ok"])
            self.assertFalse(data["drills"][0]["passed"])
            self.assertIn("injected failure", data["drills"][0]["metrics"]["error"])
            self.assertIn("FAIL", buffer.getvalue())
            self.assertIn("injected failure", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
