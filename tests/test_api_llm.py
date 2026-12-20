"""BFF 真实 LLM 装配、.env 加载、组件选择与 trace/cost 接线测试（全离线）。"""
from __future__ import annotations

import io
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import unittest
import uuid
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator
from unittest.mock import patch

from fastapi.testclient import TestClient

from api import config
from api.app import create_app
from api.dev_components import DevGrader, DevPlanner, DevTeacher
from api.llm_setup import ComponentConfigError, resolve_default_components
from api.trace import JsonlTraceSink, read_trace_events, resolve_trace_path
from llm import LLMRequest, LLMResponse, LLMUsage, build_llm_components
from tests.test_api_bff import template_db, FakeGrader, FakePlanner, FakeTeacher


# ---------------------------------------------------------------------------
# .env 加载
# ---------------------------------------------------------------------------

class EnvFileTest(unittest.TestCase):
    def test_load_env_parses_and_does_not_override_existing(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env_file = Path(directory.name) / ".env"
        env_file.write_text(
            "\n".join(
                [
                    "# comment line",
                    "",
                    'LLM_API_KEY="quoted-key"',
                    "export LLM_BASE_URL='https://example.test/v1'",
                    "LLM_MODEL=from-file",
                    "SPACED = value with spaces",
                    "EMPTY=",
                    "NOT A VALID LINE",
                    "INVALID-KEY=ignored",
                ]
            ),
            encoding="utf-8",
        )
        environ: dict[str, str] = {"LLM_MODEL": "from-shell"}
        loaded = config.load_env_file(env_file, environ=environ)
        self.assertEqual(environ["LLM_API_KEY"], "quoted-key")
        self.assertEqual(environ["LLM_BASE_URL"], "https://example.test/v1")
        self.assertEqual(environ["SPACED"], "value with spaces")
        self.assertEqual(environ["EMPTY"], "")
        # 已有 shell 变量不被 .env 覆盖
        self.assertEqual(environ["LLM_MODEL"], "from-shell")
        self.assertNotIn("LLM_MODEL", loaded)
        self.assertIn("LLM_API_KEY", loaded)
        self.assertNotIn("INVALID-KEY", environ)

    def test_missing_env_file_is_noop(self) -> None:
        environ: dict[str, str] = {}
        loaded = config.load_env_file("/nonexistent/path/.env", environ=environ)
        self.assertEqual(loaded, [])
        self.assertEqual(environ, {})

    def test_create_app_loads_env_file_without_override(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env_file = Path(directory.name) / ".env"
        env_file.write_text(
            "AIT_TEST_LOADED=from-file\nAIT_TEST_EXISTING=from-file\n",
            encoding="utf-8",
        )
        db = Path(directory.name) / "ch23.sqlite"
        shutil.copyfile(template_db(), db)
        with patch.dict(
            os.environ,
            {"AIT_TEST_EXISTING": "from-shell", "AIT_COMPONENTS": "dev"},
            clear=False,
        ):
            os.environ.pop("AIT_TEST_LOADED", None)
            with patch.object(config, "DEFAULT_ENV_PATH", env_file):
                app = create_app(
                    str(db),
                    teacher=FakeTeacher(),
                    grader=FakeGrader(),
                    planner=FakePlanner(),
                )
            self.assertEqual(os.environ.get("AIT_TEST_LOADED"), "from-file")
            self.assertEqual(os.environ.get("AIT_TEST_EXISTING"), "from-shell")
            app.state.service.close()


# ---------------------------------------------------------------------------
# 组件选择
# ---------------------------------------------------------------------------

def _fake_llm_builder(calls: list[dict[str, Any]]):
    provider = SimpleNamespace(provider_name="fake-provider", model="fake-model")
    components = SimpleNamespace(
        teacher=FakeTeacher(),
        grader=FakeGrader(),
        planner=FakePlanner(),
        provider=provider,
    )

    def build(*, trace_sink=None):
        calls.append({"trace_sink": trace_sink})
        return components

    return build, components


class ComponentSelectionTest(unittest.TestCase):
    COMPLETE_ENV = {
        "LLM_API_KEY": "sk-test-secret-123456",
        "LLM_BASE_URL": "https://example.test/v1",
        "LLM_MODEL": "demo-model",
    }

    def test_auto_with_complete_env_builds_llm_with_trace_sink(self) -> None:
        calls: list[dict[str, Any]] = []
        build, components = _fake_llm_builder(calls)
        sink_events: list[dict[str, Any]] = []
        resolved = resolve_default_components(
            mode=None,
            env=self.COMPLETE_ENV,
            build_llm=build,
            trace_sink=sink_events.append,
        )
        self.assertEqual(resolved.selection.requested, "auto")
        self.assertEqual(resolved.selection.selected, "llm")
        self.assertIs(resolved.teacher, components.teacher)
        self.assertIs(resolved.grader, components.grader)
        self.assertIs(resolved.planner, components.planner)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["trace_sink"], sink_events.append)
        self.assertEqual(len(sink_events), 1)
        event = sink_events[0]
        self.assertEqual(event["type"], "components")
        self.assertEqual(event["selected"], "llm")
        self.assertEqual(event["model"], "demo-model")
        self.assertNotIn("sk-test-secret", json.dumps(event))

    def test_openai_env_fallbacks_are_accepted(self) -> None:
        env = {
            "LLM_API_KEY": "",
            "OPENAI_API_KEY": "openai-key",
            "LLM_BASE_URL": "",
            "OPENAI_BASE_URL": "https://api.openai.test/v1",
            "LLM_MODEL": "",
            "OPENAI_MODEL": "gpt-test",
        }
        ready, missing = config.llm_config_status(env)
        self.assertTrue(ready)
        self.assertEqual(missing, [])
        calls: list[dict[str, Any]] = []
        build, _ = _fake_llm_builder(calls)
        resolved = resolve_default_components(
            mode="auto", env=env, build_llm=build
        )
        self.assertEqual(resolved.selection.selected, "llm")
        self.assertEqual(len(calls), 1)

    def test_auto_missing_env_falls_back_to_dev_with_warning(self) -> None:
        calls: list[dict[str, Any]] = []
        build, _ = _fake_llm_builder(calls)
        with self.assertLogs("ait.components", level="WARNING") as logs:
            resolved = resolve_default_components(
                mode="auto",
                env={"LLM_MODEL": "only-model"},
                build_llm=build,
            )
        self.assertEqual(resolved.selection.requested, "auto")
        self.assertEqual(resolved.selection.selected, "dev")
        self.assertIsInstance(resolved.teacher, DevTeacher)
        self.assertIsInstance(resolved.grader, DevGrader)
        self.assertIsInstance(resolved.planner, DevPlanner)
        self.assertEqual(calls, [])
        self.assertIn("LLM_API_KEY", resolved.selection.reason)
        self.assertTrue(any("LLM_API_KEY" in line for line in logs.output))

    def test_auto_build_failure_falls_back_to_dev_with_warning(self) -> None:
        def failing_build(*, trace_sink=None):
            raise RuntimeError("boom with sk-test-secret-123456")

        with self.assertLogs("ait.components", level="WARNING") as logs:
            resolved = resolve_default_components(
                mode="auto",
                env=self.COMPLETE_ENV,
                build_llm=failing_build,
            )
        self.assertEqual(resolved.selection.selected, "dev")
        self.assertIsInstance(resolved.teacher, DevTeacher)
        output = "\n".join(logs.output)
        self.assertIn("回退到 dev 组件", output)
        self.assertNotIn("sk-test-secret-123456", output)
        self.assertIn("[redacted]", output)

    def test_llm_mode_missing_env_fails_fast(self) -> None:
        called = {"build": 0}

        def build(*, trace_sink=None):
            called["build"] += 1
            return None

        with self.assertRaises(ComponentConfigError) as ctx:
            resolve_default_components(
                mode="llm",
                env={"LLM_API_KEY": "sk-test-secret-123456"},
                build_llm=build,
            )
        message = str(ctx.exception)
        self.assertIn("AIT_COMPONENTS=llm", message)
        self.assertIn("LLM_BASE_URL", message)
        self.assertIn("LLM_MODEL", message)
        self.assertNotIn("sk-test-secret-123456", message)
        self.assertEqual(called["build"], 0)

    def test_llm_mode_build_failure_fails_fast_without_leaking_key(self) -> None:
        def failing_build(*, trace_sink=None):
            raise RuntimeError("boom with sk-test-secret-123456")

        with self.assertRaises(ComponentConfigError) as ctx:
            resolve_default_components(
                mode="llm",
                env=self.COMPLETE_ENV,
                build_llm=failing_build,
            )
        message = str(ctx.exception)
        self.assertIn("AIT_COMPONENTS=llm", message)
        self.assertIn("构建真实 LLM 组件失败", message)
        self.assertNotIn("sk-test-secret-123456", message)
        self.assertIn("[redacted]", message)

    def test_dev_modes_force_dev_even_with_complete_env(self) -> None:
        calls: list[dict[str, Any]] = []
        build, _ = _fake_llm_builder(calls)
        for mode, env in (
            ("dev", self.COMPLETE_ENV),
            (None, {**self.COMPLETE_ENV, "AIT_COMPONENTS": "dev"}),
            (None, {**self.COMPLETE_ENV, "AIT_DEV_COMPONENTS": "1"}),
            # 显式 override 优先于环境变量
            ("dev", {**self.COMPLETE_ENV, "AIT_COMPONENTS": "llm"}),
        ):
            resolved = resolve_default_components(mode=mode, env=env, build_llm=build)
            self.assertEqual(resolved.selection.requested, "dev")
            self.assertEqual(resolved.selection.selected, "dev")
            self.assertIsInstance(resolved.teacher, DevTeacher)
        self.assertEqual(calls, [])

    def test_component_mode_precedence_and_invalid_value(self) -> None:
        self.assertEqual(
            config.component_mode(
                env={"AIT_COMPONENTS": "llm", "AIT_DEV_COMPONENTS": "1"}
            ),
            "llm",
        )
        self.assertEqual(
            config.component_mode(override="dev", env={"AIT_COMPONENTS": "llm"}),
            "dev",
        )
        self.assertEqual(config.component_mode(env={}), "auto")
        with self.assertRaises(ComponentConfigError):
            config.component_mode(env={"AIT_COMPONENTS": "bogus"})


# ---------------------------------------------------------------------------
# trace 写入/读取
# ---------------------------------------------------------------------------

class TraceSinkTest(unittest.TestCase):
    def test_sink_adds_timestamp_cost_and_redacts_secret(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        trace_file = Path(directory.name) / "trace.jsonl"
        sink = JsonlTraceSink(
            trace_file,
            env={"LLM_API_KEY": "sk-hidden-key-999999"},
        )
        sink(
            {
                "type": "llm_call",
                "mode": "complete",
                "purpose": "explain",
                "latency_ms": 12,
                "prompt_tokens": 3,
                "completion_tokens": 4,
                "total_tokens": 7,
                "cost_rmb": 0.002,
                "error": "auth failed for sk-hidden-key-999999",
                "nested": {"token": "sk-hidden-key-999999"},
            }
        )
        sink({"type": "llm_call", "mode": "stream", "purpose": "explain"})
        raw = trace_file.read_text(encoding="utf-8")
        self.assertNotIn("sk-hidden-key-999999", raw)
        events = read_trace_events(trace_file, 10)
        self.assertEqual(len(events), 2)
        first, second = events
        self.assertIn("ts", first)
        self.assertIsInstance(first["ts"], float)
        self.assertEqual(first["cost_rmb"], 0.002)
        self.assertEqual(first["total_tokens"], 7)
        self.assertEqual(first["purpose"], "explain")
        self.assertIn("[redacted]", first["error"])
        self.assertIn("[redacted]", first["nested"]["token"])
        self.assertIsNone(second["cost_rmb"])
        # 成本字段统一为 RMB，不再写 cost_usd。
        self.assertNotIn("cost_usd", first)
        self.assertNotIn("cost_usd", second)
        self.assertEqual(read_trace_events(trace_file, 1), [second])
        self.assertEqual(read_trace_events(trace_file, 0), [])

    def test_sink_is_safe_for_concurrent_writes_and_read_order(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        trace_file = Path(directory.name) / "trace.jsonl"
        sink = JsonlTraceSink(trace_file)
        errors: list[BaseException] = []

        def worker(worker_id: int) -> None:
            try:
                for index in range(20):
                    sink(
                        {
                            "type": "llm_call",
                            "purpose": "test",
                            "worker": worker_id,
                            "i": index,
                        }
                    )
            except BaseException as exc:  # pragma: no cover - failure reporting
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
        self.assertEqual(errors, [])
        events = read_trace_events(trace_file, 500)
        self.assertEqual(len(events), 80)
        for event in events:
            self.assertIn("ts", event)
            self.assertEqual(event["type"], "llm_call")

    def test_resolve_trace_path_precedence(self) -> None:
        self.assertEqual(
            resolve_trace_path("/tmp/explicit.jsonl", env={"AIT_TRACE_PATH": "/tmp/env.jsonl"}),
            Path("/tmp/explicit.jsonl"),
        )
        self.assertEqual(
            resolve_trace_path(None, env={"AIT_TRACE_PATH": "/tmp/env.jsonl"}),
            Path("/tmp/env.jsonl"),
        )
        self.assertEqual(
            resolve_trace_path(None, env={}),
            config.REPO_ROOT / "trace.jsonl",
        )

    def test_server_help_mentions_component_and_trace_flags(self) -> None:
        from api import server

        buffer = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), patch.object(
            config, "DEFAULT_ENV_PATH", Path("/nonexistent/.env")
        ), redirect_stdout(buffer), self.assertRaises(SystemExit) as ctx:
            server.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        help_text = buffer.getvalue()
        self.assertIn("--components", help_text)
        self.assertIn("--trace-path", help_text)
        self.assertIn("AIT_COMPONENTS", help_text)


# ---------------------------------------------------------------------------
# create_app 端到端（fake provider，无网络）
# ---------------------------------------------------------------------------

class FakeLLMProvider:
    provider_name = "fake"
    model = "fake-model"

    def __init__(self) -> None:
        self.complete_calls: list[LLMRequest] = []
        self.stream_calls: list[LLMRequest] = []
        self.last_stream_finish_reason: str | None = None
        self.last_stream_usage: LLMUsage | None = None

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.complete_calls.append(request)
        purpose = request.metadata.get("purpose")
        if purpose == "explain_plan":
            payload = json.loads(request.messages[1]["content"])
            block_ids = [
                int(block["id"])
                for block in payload.get("blocks") or []
                if block.get("id") is not None
            ]
            limit = 12
            if not block_ids:
                groups: list[list[int]] = [[]]
            elif len(block_ids) > limit:
                groups = [block_ids]
            else:
                size = max(1, (len(block_ids) + 3) // 4)
                groups = [
                    block_ids[i : i + size]
                    for i in range(0, len(block_ids), size)
                ][:4]
            segments = [
                {
                    "segment_id": f"seg:{index}",
                    "title": f"第 {index + 1} 段",
                    "goal": "g",
                    "block_ids": group,
                }
                for index, group in enumerate(groups)
                if group
            ]
            text = json.dumps({"segments": segments}, ensure_ascii=False)
        else:
            text = "老师反馈：做得好。"
        return LLMResponse(
            text=text,
            model="fake-model",
            usage=LLMUsage(
                prompt_tokens=10,
                completion_tokens=5,
                total_tokens=15,
                cost_rmb=0.001,
            ),
            finish_reason="stop",
        )

    def stream(self, request: LLMRequest) -> Iterator[str]:
        self.stream_calls.append(request)
        yield "讲解第一段。"
        yield "讲解第二段。"
        self.last_stream_finish_reason = "stop"
        self.last_stream_usage = LLMUsage(
            prompt_tokens=20,
            completion_tokens=7,
            total_tokens=27,
            cost_rmb=None,
        )


class CreateAppLLMTraceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = Path(self.dir.name) / "ch23.sqlite"
        shutil.copyfile(template_db(), self.db)
        conn = sqlite3.connect(self.db)
        conn.execute(
            "INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) "
            "VALUES (1, 2, 10, 1, 1797550000000)"
        )
        conn.commit()
        conn.close()
        self.trace_file = Path(self.dir.name) / "trace.jsonl"

    def _parse_sse(self, text: str) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for block in text.replace("\r\n", "\n").split("\n\n"):
            data_line = None
            for line in block.splitlines():
                if line.startswith("data: "):
                    data_line = line[len("data: "):]
            if data_line:
                events.append(json.loads(data_line))
        return events

    def test_create_app_builds_real_components_with_trace_sink_and_api_trace(self) -> None:
        provider = FakeLLMProvider()
        captured: dict[str, Any] = {}

        def fake_build(*, trace_sink=None, **kwargs):
            captured["trace_sink"] = trace_sink
            component = build_llm_components(provider=provider, trace_sink=trace_sink)
            return SimpleNamespace(
                teacher=component.teacher,
                grader=component.grader,
                planner=component.planner,
                provider=provider,
                gateway=component.gateway,
            )

        env = {
            "AIT_COMPONENTS": "llm",
            "LLM_API_KEY": "sk-test-secret-123456",
            "LLM_BASE_URL": "https://example.test/v1",
            "LLM_MODEL": "fake-model",
        }
        with patch.dict(os.environ, env, clear=False), patch(
            "llm.build_llm_components", side_effect=fake_build
        ):
            app = create_app(str(self.db), trace_path=str(self.trace_file))
        self.addCleanup(app.state.service.close)

        selection = app.state.component_selection
        self.assertIsNotNone(selection)
        self.assertEqual(selection.selected, "llm")
        sink = captured.get("trace_sink")
        self.assertIsInstance(sink, JsonlTraceSink)
        self.assertEqual(Path(sink.path), self.trace_file)
        self.assertEqual(app.state.service.trace_path, self.trace_file)

        client = TestClient(app)
        login = client.post("/api/auth/dev-login", json={})
        self.assertEqual(login.status_code, 200, login.text)
        opened = client.post("/api/lessons", json={"chapter_id": "ch23"})
        self.assertEqual(opened.status_code, 200, opened.text)
        lesson_id = opened.json()["lesson_id"]
        action = {
            "type": "start",
            "action_id": str(uuid.uuid4()),
            "expected_version": opened.json()["snapshot"]["version"],
        }
        response = client.post(
            f"/api/lessons/{lesson_id}/turn", json={"action": action}
        )
        self.assertEqual(response.status_code, 200, response.text)
        events = self._parse_sse(response.text)
        types = [event["type"] for event in events]
        self.assertIn("stream_delta", types)
        self.assertIn("prompt", types)
        self.assertIn("turn_completed", types)
        streamed = "".join(
            event["text"] for event in events if event["type"] == "stream_delta"
        )
        self.assertEqual(streamed, "讲解第一段。讲解第二段。")

        response = client.get("/api/trace?n=100")
        self.assertEqual(response.status_code, 200, response.text)
        trace_entries = response.json()
        self.assertGreaterEqual(len(trace_entries), 3)
        self.assertEqual(trace_entries[0]["type"], "components")
        self.assertEqual(trace_entries[0]["selected"], "llm")
        self.assertEqual(trace_entries[0]["mode"], "llm")

        llm_calls = [
            entry for entry in trace_entries if entry.get("type") == "llm_call"
        ]
        by_purpose = {}
        for entry in llm_calls:
            by_purpose.setdefault(entry.get("purpose"), []).append(entry)
        self.assertIn("explain_plan", by_purpose)
        self.assertIn("explain", by_purpose)

        plan_entry = by_purpose["explain_plan"][0]
        self.assertEqual(plan_entry["mode"], "complete")
        self.assertEqual(plan_entry["total_tokens"], 15)
        self.assertEqual(plan_entry["prompt_tokens"], 10)
        self.assertEqual(plan_entry["completion_tokens"], 5)
        self.assertEqual(plan_entry["cost_rmb"], 0.001)
        self.assertEqual(plan_entry["cache_hit_tokens"], 0)
        self.assertEqual(plan_entry["cache_miss_tokens"], 0)
        self.assertIsInstance(plan_entry["latency_ms"], int)
        self.assertTrue(str(plan_entry["trace_id"]).startswith("tr_"))
        self.assertIn("prompt_hash", plan_entry)
        self.assertIsInstance(plan_entry["ts"], float)

        explain_entry = by_purpose["explain"][0]
        self.assertEqual(explain_entry["mode"], "stream")
        self.assertEqual(explain_entry["total_tokens"], 27)
        self.assertEqual(explain_entry["purpose"], "explain")
        self.assertIn("latency_ms", explain_entry)
        self.assertIn("cost_rmb", explain_entry)
        self.assertIsNone(explain_entry["cost_rmb"])
        self.assertIn("cache_hit_tokens", explain_entry)
        self.assertIn("cache_miss_tokens", explain_entry)
        self.assertIsInstance(explain_entry["ts"], float)

        ordering = [
            entry.get("purpose") or entry.get("type") for entry in trace_entries
        ]
        self.assertLess(ordering.index("explain_plan"), ordering.index("explain"))

        raw_trace = self.trace_file.read_text(encoding="utf-8")
        self.assertNotIn("sk-test-secret-123456", raw_trace)
        self.assertNotIn("讲解第一段", raw_trace)

    def test_create_app_llm_mode_failure_does_not_fall_back(self) -> None:
        env = {
            "AIT_COMPONENTS": "llm",
            "LLM_API_KEY": "",
            "OPENAI_API_KEY": "",
            "LLM_BASE_URL": "",
            "OPENAI_BASE_URL": "",
            "LLM_MODEL": "",
            "OPENAI_MODEL": "",
        }
        with patch.dict(os.environ, env, clear=False):
            with self.assertRaises(ComponentConfigError) as ctx:
                create_app(str(self.db), trace_path=str(self.trace_file), components="llm")
        self.assertIn("LLM_API_KEY", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
