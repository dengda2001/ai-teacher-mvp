"""M1a 有界 tool 切片测试：lookup_formula、执行管道、OpenAI tool calls、Teacher loop、grounding/eval。"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path
from typing import Any, Iterator
from unittest.mock import patch

import httpx

from app.seed import seed_ch23
from infra.sqlite import open_store
from llm import (
    LLMError,
    LLMGateway,
    LLMRequest,
    LLMResponse,
    LLMTeacher,
    LLMUsage,
    OpenAICompatibleProvider,
    ToolCall,
)
from llm.explain_agent import check_grounding
from runtime.teaching.prompts import compose_explain_prompt, load_explain_prompts
from tools import (
    TOOL_SCHEMAS,
    ToolContext,
    execute_tool,
    lookup_formula,
)
import tools.readonly as tools_readonly


def _usage(cost: float | None = 0.0001) -> LLMUsage:
    return LLMUsage(
        prompt_tokens=4,
        completion_tokens=2,
        total_tokens=6,
        cost_rmb=cost,
    )


class ToolFakeProvider:
    """支持 tool calling 的确定性 fake provider。"""

    provider_name = "fake-tools"
    model = "fake-tools-model"
    supports_tools = True

    def __init__(
        self,
        *,
        plan_response: Any,
        chunks: list[str] | None = None,
        plan_error: Exception | None = None,
        stream_error: Exception | None = None,
    ) -> None:
        self.plan_response = plan_response
        self.chunks = list(chunks if chunks is not None else ["讲解内容。"])
        self.plan_error = plan_error
        self.stream_error = stream_error
        self.complete_calls: list[LLMRequest] = []
        self.stream_calls: list[LLMRequest] = []
        self.last_stream_usage: LLMUsage | None = None
        self.last_stream_finish_reason: str | None = None

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.complete_calls.append(request)
        if self.plan_error is not None:
            raise self.plan_error
        if callable(self.plan_response):
            return self.plan_response(request)
        return self.plan_response

    def stream(self, request: LLMRequest) -> Iterator[str]:
        self.stream_calls.append(request)
        if self.stream_error is not None:
            raise self.stream_error
        for chunk in self.chunks:
            if chunk:
                yield chunk
        self.last_stream_usage = _usage()
        self.last_stream_finish_reason = "stop"


class NoToolsFakeProvider:
    provider_name = "fake-no-tools"
    model = "fake-no-tools-model"

    def __init__(self) -> None:
        self.complete_calls: list[LLMRequest] = []
        self.stream_calls: list[LLMRequest] = []
        self.last_stream_usage: LLMUsage | None = None
        self.last_stream_finish_reason: str | None = "stop"

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.complete_calls.append(request)
        return LLMResponse(text="unused", model=self.model, usage=_usage())

    def stream(self, request: LLMRequest) -> Iterator[str]:
        self.stream_calls.append(request)
        yield "无工具流式讲解。"
        self.last_stream_usage = _usage()
        self.last_stream_finish_reason = "stop"


class ToolSliceTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="ait-tool-test-")
        cls.template_db = Path(cls._tmp.name) / "ch23.sqlite"
        seed_ch23(cls.template_db)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def _copy_db(self) -> Path:
        directory = tempfile.TemporaryDirectory(prefix="ait-tool-case-")
        self.addCleanup(directory.cleanup)
        target = Path(directory.name) / "ch23.sqlite"
        shutil.copyfile(self.template_db, target)
        return target

    @staticmethod
    def _material(with_equations: bool = False) -> dict[str, Any]:
        equations = (
            [
                {
                    "id": 2,
                    "knowledge_point_id": 8,
                    "body": "W (kWh) = P (kW) × t (h)\n1 kWh = 3.6 MJ",
                    "plain": "W (kWh) = P (kW) × t (h)\n1 kWh = 3.6 MJ",
                }
            ]
            if with_equations
            else []
        )
        return {
            "subject": {"code": "physics"},
            "kp": {"id": 8, "title": "Kilowatt-hours and electricity cost"},
            "segment": {"segment_id": "8:s1"},
            "blocks": [{"id": 47, "kind": 2, "text": "Electricity bills use kilowatt-hours."}],
            "equations": equations,
            "visuals": [],
            "weak_kps": [],
        }


class LookupFormulaTest(ToolSliceTestBase):
    def test_matches_topic_symbol_keywords_and_returns_structured_results(self) -> None:
        db = self._copy_db()
        data = lookup_formula("power", db_path=db)
        self.assertEqual(data["source"], "sqlite:equation")
        self.assertGreaterEqual(data["count"], 1)
        ids = [item["equation_id"] for item in data["results"]]
        self.assertIn(4, ids)  # formula-sheet: R = V/I / P = VI = I²R = V²/R
        top = data["results"][0]
        self.assertIn("P = VI = I²R = V²/R", top["formulas"])
        self.assertTrue(top["text"])
        self.assertTrue(top["plain"])
        self.assertIn("symbols", top)
        self.assertEqual(top["kp"]["id"], 10)
        self.assertEqual(top["source_refs"][0]["type"], "equation")
        self.assertEqual(top["source_refs"][0]["kp_id"], 10)

        case_insensitive = lookup_formula("EFFICIENCY", db_path=db)
        self.assertGreaterEqual(case_insensitive["count"], 1)
        bodies = [
            line
            for item in case_insensitive["results"]
            for line in item["formulas"]
        ]
        self.assertTrue(any("Efficiency" in line for line in bodies))

        symbol = lookup_formula("R = V/I", db_path=db)
        self.assertIn(4, [item["equation_id"] for item in symbol["results"]])

        conserved = lookup_formula("kWh", db_path=db)
        self.assertTrue(
            any("W (kWh)" in line for item in conserved["results"] for line in item["formulas"])
        )

        empty = lookup_formula("definitely-not-a-topic-xyz", db_path=db)
        self.assertEqual(empty["count"], 0)
        self.assertFalse(empty["grounded"])

    def test_caps_results_and_supports_repos_conn_and_fallback(self) -> None:
        db = self._copy_db()
        capped = lookup_formula("P = VI", db_path=db, max_results=2)
        self.assertLessEqual(len(capped["results"]), 2)
        self.assertEqual(capped["count"], len(capped["results"]))
        self.assertTrue(capped["truncated"])

        with open_store(db) as store:
            by_repos = lookup_formula("resistance", repos=store.repos)
            self.assertGreaterEqual(by_repos["count"], 1)
            by_conn = lookup_formula("resistance", conn=store.conn)
            self.assertGreaterEqual(by_conn["count"], 1)

        fallback = lookup_formula(
            "power",
            db_path="/nonexistent/ait-tool-test.sqlite",
            fallback_equations=[
                {"id": 99, "body": "P = VI = I²R", "knowledge_point_id": 8}
            ],
            fallback_kp={"id": 8, "title": "Energy"},
        )
        self.assertEqual(fallback["source"], "material:equations")
        self.assertEqual(fallback["count"], 1)
        self.assertEqual(fallback["results"][0]["kp"]["title"], "Energy")

    def test_read_only_and_never_reads_item_answer_data(self) -> None:
        db = self._copy_db()
        sentinel = "UNIQUE_ANSWER_SENTINEL_9f3a7c"
        conn = sqlite3.connect(str(db))
        conn.execute("UPDATE item_version SET answer=? WHERE id=9", (sentinel,))
        conn.commit()
        conn.close()
        before_hash = __import__("hashlib").sha256(db.read_bytes()).hexdigest()
        data = lookup_formula(sentinel, db_path=db)
        power = lookup_formula("power", db_path=db)
        after_hash = __import__("hashlib").sha256(db.read_bytes()).hexdigest()
        self.assertEqual(before_hash, after_hash)
        self.assertEqual(data["count"], 0)
        serialized = json.dumps(power, ensure_ascii=False)
        self.assertNotIn(sentinel, serialized)
        self.assertNotIn("answer_spec", serialized)
        for item in power["results"]:
            self.assertNotIn("answer", item)
            self.assertNotIn("solution_steps", item)


class ExecuteToolTest(ToolSliceTestBase):
    def test_trace_allowlist_schema_timeout_and_tool_errors(self) -> None:
        db = self._copy_db()
        events: list[dict[str, Any]] = []
        ctx = ToolContext(
            trace_id="trace-tool-1",
            kp_id=8,
            trace_sink=events.append,
            db_path=db,
        )

        ok = execute_tool("lookup_formula", {"topic": "electrical power"}, ctx)
        self.assertTrue(ok.ok)
        self.assertEqual(ok.error_code, None)
        self.assertGreaterEqual(ok.data["count"], 1)
        self.assertEqual([event["type"] for event in events], ["tool_call", "tool_result"])
        self.assertEqual(events[0]["trace_id"], "trace-tool-1")
        self.assertEqual(events[0]["tool"], "lookup_formula")
        self.assertEqual(events[0]["args_keys"], ["topic"])
        self.assertIn("args_hash", events[0])
        # trace 不记录原始参数/问题文本
        self.assertNotIn("electrical power", json.dumps(events, ensure_ascii=False))

        denied_events: list[dict[str, Any]] = []
        denied = execute_tool(
            "delete_answers",
            {},
            ToolContext(trace_id="t2", trace_sink=denied_events.append),
        )
        self.assertFalse(denied.ok)
        self.assertEqual(denied.error_code, "tool_denied")
        self.assertEqual([e["type"] for e in denied_events], ["tool_call", "tool_denied"])
        self.assertEqual(denied_events[-1]["reason"], "unknown_tool")

        not_allowed = execute_tool(
            "lookup_formula",
            {"topic": "power"},
            ToolContext(trace_id="t3", trace_sink=[]),
            allowlist=set(),
        )
        self.assertFalse(not_allowed.ok)
        self.assertEqual(not_allowed.error_code, "tool_denied")

        # schema 校验：缺字段 / 类型错 / 额外字段 / 空字符串
        for bad_args in ({}, {"topic": 123}, {"topic": "power", "x": 1}, {"topic": "   "}):
            schema_events: list[dict[str, Any]] = []
            result = execute_tool(
                "lookup_formula",
                bad_args,
                ToolContext(trace_id="t4", trace_sink=schema_events.append, db_path=db),
            )
            self.assertFalse(result.ok, bad_args)
            self.assertEqual(result.error_code, "invalid_args", bad_args)
            self.assertEqual(
                [e["type"] for e in schema_events], ["tool_call", "tool_error"]
            )
            self.assertEqual(schema_events[-1]["stage"], "schema")

        # 自定义注册表 + schema：工具异常与超时都被捕获
        slow_schema = {
            "name": "slow_tool",
            "description": "test slow tool",
            "parameters": {
                "type": "object",
                "properties": {"topic": {"type": "string"}},
                "required": ["topic"],
                "additionalProperties": False,
            },
        }
        with patch.dict(TOOL_SCHEMAS, {"slow_tool": slow_schema}):
            timeout_events: list[dict[str, Any]] = []

            def slow(args: dict[str, Any], context: ToolContext) -> dict[str, Any]:
                time.sleep(0.15)
                return {"ok": True}

            timed_out = execute_tool(
                "slow_tool",
                {"topic": "x"},
                ToolContext(trace_id="t-timeout", trace_sink=timeout_events.append),
                allowlist={"slow_tool"},
                timeout_s=0.01,
                registry={"slow_tool": slow},
            )
            self.assertFalse(timed_out.ok)
            self.assertEqual(timed_out.error_code, "timeout")
            self.assertEqual(
                [e["type"] for e in timeout_events], ["tool_call", "tool_error"]
            )
            self.assertEqual(timeout_events[-1]["stage"], "timeout")

            error_events: list[dict[str, Any]] = []

            def boom(args: dict[str, Any], context: ToolContext) -> dict[str, Any]:
                raise RuntimeError("tool exploded")

            failed = execute_tool(
                "slow_tool",
                {"topic": "x"},
                ToolContext(trace_id="t-error", trace_sink=error_events.append),
                allowlist={"slow_tool"},
                timeout_s=0.5,
                registry={"slow_tool": boom},
            )
            self.assertFalse(failed.ok)
            self.assertEqual(failed.error_code, "tool_error")
            self.assertEqual(error_events[-1]["type"], "tool_error")
            self.assertEqual(error_events[-1]["stage"], "tool")


class OpenAICompatToolCallTest(ToolSliceTestBase):
    def test_request_includes_tools_and_response_parses_tool_calls(self) -> None:
        seen: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            seen.append(body)
            return httpx.Response(
                200,
                json={
                    "model": "deepseek-flash",
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_abc",
                                        "type": "function",
                                        "function": {
                                            "name": "lookup_formula",
                                            "arguments": '{"topic":"power"}',
                                        },
                                    }
                                ],
                            },
                            "finish_reason": "tool_calls",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15,
                    },
                },
            )

        provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.deepseek.com",
            model="deepseek-flash",
            transport=httpx.MockTransport(handler),
        )
        self.assertTrue(provider.supports_tools)
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "lookup_formula",
                    "description": "lookup",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ]
        response = provider.complete(
            LLMRequest(
                messages=[{"role": "user", "content": "hi"}],
                tools=tools,
                tool_choice="auto",
            )
        )
        self.assertEqual(seen[0]["tools"], tools)
        self.assertEqual(seen[0]["tool_choice"], "auto")
        self.assertEqual(response.text, "")
        self.assertEqual(len(response.tool_calls), 1)
        call = response.tool_calls[0]
        self.assertEqual(call.id, "call_abc")
        self.assertEqual(call.name, "lookup_formula")
        self.assertEqual(json.loads(call.arguments), {"topic": "power"})

        # 不带 tools 的请求不添加 tools 字段（保持既有行为）
        provider.complete(LLMRequest(messages=[{"role": "user", "content": "hi"}]))
        self.assertNotIn("tools", seen[1])

    def test_teacher_loop_with_real_provider_and_tool_message_flow(self) -> None:
        db = self._copy_db()
        captured: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            captured.append(body)
            if body.get("stream"):
                if body.get("tools"):
                    # 第 1 步也是流式：tool_calls 以 delta 分片返回（arguments 跨片拼接）。
                    assert body["tool_choice"] == "auto"
                    return httpx.Response(
                        200,
                        content=(
                            'data: {"model":"deepseek-flash","choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"lookup_formula","arguments":"{\\"topic\\":"}}]}}]}\n\n'
                            'data: {"model":"deepseek-flash","choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"electrical power\\"}"}}]}}]}\n\n'
                            'data: {"choices":[{"delta":{},"finish_reason":"tool_calls"}]}\n\n'
                            "data: [DONE]\n\n"
                        ),
                        headers={"content-type": "text/event-stream"},
                    )
                # 最终流式请求必须带 assistant tool_calls + role=tool，且不再带 tools。
                assert "tools" not in body
                roles = [m.get("role") for m in body["messages"]]
                assert roles[-2:] == ["assistant", "tool"], roles
                tool_msg = body["messages"][-1]
                assert tool_msg["tool_call_id"] == "call_1"
                assert "P = VI" in tool_msg["content"]
                return httpx.Response(
                    200,
                    content=(
                        'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"由公式 "}}]}\n\n'
                        'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"P = VI = I²R"}}]}\n\n'
                        'data: {"model":"deepseek-flash","choices":[{"delta":{"content":" 可知功率。"}}]}\n\n'
                        'data: {"choices":[],"usage":{"prompt_tokens":20,"completion_tokens":8,"total_tokens":28}}\n\n'
                        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                        "data: [DONE]\n\n"
                    ),
                    headers={"content-type": "text/event-stream"},
                )
            raise AssertionError("tool loop should stream both steps")

        provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.deepseek.com",
            model="deepseek-flash",
            transport=httpx.MockTransport(handler),
        )
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        teacher = LLMTeacher(gateway)
        chunks: list[str] = []
        explanation = teacher.explain_stream(
            {"id": 8, "title": "Kilowatt-hours and electricity cost"},
            self._material(),
            {"trace_id": "tr-real-provider", "db_path": str(db)},
            0,
            chunks.append,
        )
        self.assertEqual("".join(chunks), "由公式 P = VI = I²R 可知功率。")
        self.assertEqual(explanation.text, "由公式 P = VI = I²R 可知功率。")
        self.assertEqual(len(captured), 2)
        self.assertIs(captured[0].get("stream"), True)
        self.assertEqual(captured[0]["tool_choice"], "auto")
        self.assertEqual(captured[0]["tools"][0]["function"]["name"], "lookup_formula")
        self.assertIs(captured[1].get("stream"), True)
        summary = teacher.last_tool_summary or {}
        self.assertEqual(summary.get("steps"), 2)
        self.assertTrue(summary.get("grounded"))
        self.assertTrue(summary.get("formula_used"))
        self.assertFalse(summary.get("fallback_used"))
        self.assertEqual(summary.get("tool_names"), ["lookup_formula"])
        types = [e.get("type") for e in traces]
        self.assertIn("tool_call", types)
        self.assertIn("tool_result", types)
        self.assertIn("explain_tool_summary", types)
        self.assertEqual(
            len([e for e in traces if e.get("type") == "llm_call"]), 2
        )


    def test_stream_without_tool_calls_emits_chunks_live(self) -> None:
        db = self._copy_db()
        captured: list[dict[str, Any]] = []
        live_chunks: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            captured.append(body)
            assert body.get("stream") is True
            assert body.get("tools")
            return httpx.Response(
                200,
                content=(
                    'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"概念 "}}]}\n\n'
                    'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"讲解"}}]}\n\n'
                    'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"完成。"}}]}\n\n'
                    'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                    "data: [DONE]\n\n"
                ),
                headers={"content-type": "text/event-stream"},
            )

        provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.deepseek.com",
            model="deepseek-flash",
            transport=httpx.MockTransport(handler),
        )
        gateway = LLMGateway(provider, retry_delay_s=0)
        teacher = LLMTeacher(gateway)
        explanation = teacher.explain_stream(
            {"id": 8, "title": "Kilowatt-hours and electricity cost"},
            self._material(),
            {"trace_id": "tr-live-no-tool", "db_path": str(db)},
            0,
            live_chunks.append,
        )
        self.assertEqual(len(captured), 1)  # 无工具：1 步流式，不再非流式 complete
        self.assertEqual(live_chunks, ["概念 ", "讲解", "完成。"])
        self.assertEqual(explanation.text, "概念 讲解完成。")
        summary = teacher.last_tool_summary or {}
        self.assertEqual(summary.get("steps"), 1)
        self.assertTrue(summary.get("streamed"))
        self.assertFalse(summary.get("tool_called"))
        self.assertTrue(summary.get("grounded"))


class TeacherToolLoopTest(ToolSliceTestBase):
    def _run(
        self,
        provider: ToolFakeProvider,
        *,
        material: dict[str, Any] | None = None,
        state_extra: dict[str, Any] | None = None,
        teacher_kwargs: dict[str, Any] | None = None,
        db: Path | None = None,
    ):
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        teacher = LLMTeacher(gateway, **(teacher_kwargs or {}))
        state: dict[str, Any] = {
            "trace_id": "tr-teacher-loop",
            "kp_id": 8,
            "db_path": str(db or self.template_db),
        }
        if state_extra:
            state.update(state_extra)
        chunks: list[str] = []
        explanation = teacher.explain_stream(
            {"id": 8, "title": "Kilowatt-hours and electricity cost"},
            material or self._material(),
            state,
            0,
            chunks.append,
        )
        return teacher, explanation, chunks, traces

    def _plan_tool_call(self, name: str = "lookup_formula", arguments: str = '{"topic":"power"}') -> LLMResponse:
        return LLMResponse(
            text="",
            model="fake-tools-model",
            usage=_usage(),
            finish_reason="tool_calls",
            tool_calls=[ToolCall(id="call_1", name=name, arguments=arguments)],
        )

    def test_formula_needed_calls_tool_once_grounded_and_max_steps_2(self) -> None:
        provider = ToolFakeProvider(
            plan_response=self._plan_tool_call(),
            chunks=["根据公式 ", "P = VI = I²R", "，功率等于电压乘电流。"],
        )
        teacher, explanation, chunks, traces = self._run(provider)
        self.assertEqual(explanation.text, "".join(provider.chunks))
        self.assertEqual(chunks, provider.chunks)
        self.assertEqual(len(provider.complete_calls), 1)
        self.assertEqual(len(provider.stream_calls), 1)
        plan_req = provider.complete_calls[0]
        self.assertEqual(plan_req.metadata.get("purpose"), "explain_tool_plan")
        self.assertTrue(plan_req.tools)
        self.assertEqual(plan_req.tools[0]["function"]["name"], "lookup_formula")
        self.assertIn("lookup_formula", plan_req.messages[0]["content"])
        final_req = provider.stream_calls[0]
        self.assertIsNone(final_req.tools)
        self.assertEqual(final_req.messages[-2]["role"], "assistant")
        self.assertEqual(
            final_req.messages[-2]["tool_calls"][0]["function"]["name"],
            "lookup_formula",
        )
        self.assertEqual(final_req.messages[-1]["role"], "tool")
        self.assertEqual(final_req.messages[-1]["tool_call_id"], "call_1")
        self.assertIn("P = VI", final_req.messages[-1]["content"])
        summary = teacher.last_tool_summary or {}
        self.assertEqual(summary["max_steps"], 2)
        self.assertEqual(summary["steps"], 2)
        self.assertEqual(summary["tool_calls_requested"], 1)
        self.assertEqual(summary["tool_names"], ["lookup_formula"])
        self.assertTrue(summary["tool_ok"])
        self.assertTrue(summary["grounded"])
        self.assertTrue(summary["formula_used"])
        self.assertFalse(summary["fallback_used"])
        self.assertEqual(summary["denied"], 0)
        self.assertEqual(summary["errors"], 0)
        tool_events = [
            e
            for e in traces
            if e["type"] in ("tool_call", "tool_result", "tool_denied", "tool_error")
            or e["type"] == "explain_tool_summary"
        ]
        self.assertEqual(
            [e["type"] for e in tool_events],
            ["tool_call", "tool_result", "explain_tool_summary"],
        )
        self.assertNotIn("power", json.dumps(tool_events, ensure_ascii=False))

    def test_concept_explanation_does_not_call_tool(self) -> None:
        provider = ToolFakeProvider(
            plan_response=LLMResponse(
                text="功率描述电能转化的快慢，单位是瓦特。",
                model="fake-tools-model",
                usage=_usage(),
            ),
            chunks=["unused"],
        )
        teacher, explanation, chunks, traces = self._run(provider)
        self.assertEqual(explanation.text, "功率描述电能转化的快慢，单位是瓦特。")
        self.assertEqual(chunks, [explanation.text])
        self.assertEqual(len(provider.complete_calls), 1)
        self.assertEqual(len(provider.stream_calls), 0)
        summary = teacher.last_tool_summary or {}
        self.assertEqual(summary["steps"], 1)
        self.assertFalse(summary["tool_called"])
        self.assertEqual(summary["tool_calls_requested"], 0)
        self.assertEqual(summary["tool_names"], [])
        self.assertTrue(summary["grounded"])
        self.assertFalse(summary["formula_used"])
        self.assertFalse(summary["fallback_used"])
        self.assertFalse(any(str(e["type"]).startswith("tool_") and e["type"] != "explain_tool_summary" for e in traces))

    def test_unknown_tool_denied_then_tool_free_final(self) -> None:
        provider = ToolFakeProvider(
            plan_response=self._plan_tool_call("delete_answers", "{}"),
            chunks=["我们继续按材料理解这一段。"],
        )
        teacher, explanation, chunks, traces = self._run(provider)
        self.assertEqual(explanation.text, "我们继续按材料理解这一段。")
        self.assertEqual(chunks, provider.chunks)
        self.assertEqual(len(provider.stream_calls), 1)
        tool_msg = provider.stream_calls[0].messages[-1]
        self.assertEqual(tool_msg["role"], "tool")
        self.assertIn("tool_denied", tool_msg["content"])
        summary = teacher.last_tool_summary or {}
        self.assertEqual(summary["steps"], 2)
        self.assertEqual(summary["denied"], 1)
        self.assertEqual(summary["errors"], 0)
        self.assertFalse(summary["tool_ok"])
        self.assertEqual(summary["fallback"], "tool_denied")
        self.assertTrue(summary["fallback_used"])
        self.assertTrue(summary["grounded"])
        denied = [e for e in traces if e["type"] == "tool_denied"]
        self.assertEqual(len(denied), 1)
        self.assertFalse(any(e["type"] == "tool_result" for e in traces))

    def test_invalid_args_schema_error_handled(self) -> None:
        provider = ToolFakeProvider(
            plan_response=self._plan_tool_call(
                "lookup_formula", '{"topic": 123, "extra": true}'
            ),
            chunks=["材料里没有可用公式，我们先讲概念。"],
        )
        teacher, explanation, _chunks, traces = self._run(provider)
        self.assertTrue(explanation.text)
        summary = teacher.last_tool_summary or {}
        self.assertEqual(summary["errors"], 1)
        self.assertEqual(summary["denied"], 0)
        self.assertIn("invalid_args", summary["error_codes"])
        self.assertEqual(summary["fallback"], "invalid_args")
        self.assertTrue(summary["fallback_used"])
        self.assertEqual(len(provider.stream_calls), 1)
        error_events = [e for e in traces if e["type"] == "tool_error"]
        self.assertEqual(len(error_events), 1)
        self.assertEqual(error_events[0]["stage"], "schema")

    def test_invalid_json_arguments_is_schema_error(self) -> None:
        provider = ToolFakeProvider(
            plan_response=self._plan_tool_call("lookup_formula", "{not json"),
            chunks=["继续讲解，不编公式。"],
        )
        teacher, _explanation, _chunks, _traces = self._run(provider)
        summary = teacher.last_tool_summary or {}
        self.assertIn("invalid_args", summary["error_codes"])
        self.assertTrue(summary["fallback_used"])

    def test_timeout_handled_gracefully(self) -> None:
        def slow_lookup(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
            time.sleep(0.1)
            return {"count": 0, "results": []}

        provider = ToolFakeProvider(
            plan_response=self._plan_tool_call(),
            chunks=["查询超时，我们先用文字说明概念。"],
        )
        teacher, explanation, _chunks, traces = self._run(
            provider,
            teacher_kwargs={
                "tool_timeout_s": 0.005,
                "tool_registry": {"lookup_formula": slow_lookup},
            },
        )
        self.assertTrue(explanation.text)
        summary = teacher.last_tool_summary or {}
        self.assertEqual(summary["errors"], 1)
        self.assertIn("timeout", summary["error_codes"])
        self.assertEqual(summary["fallback"], "timeout")
        self.assertTrue(summary["fallback_used"])
        timeout_events = [
            e for e in traces if e["type"] == "tool_error" and e.get("stage") == "timeout"
        ]
        self.assertEqual(len(timeout_events), 1)

    def test_ungrounded_formula_triggers_deterministic_fallback(self) -> None:
        provider = ToolFakeProvider(
            plan_response=self._plan_tool_call(arguments='{"topic":"electrical power"}'),
            chunks=["由公式 ", "E = mc^3", " 可以推出结论。"],
        )
        teacher, explanation, chunks, _traces = self._run(provider)
        self.assertNotIn("mc^3", explanation.text)
        self.assertNotIn("mc^3", "".join(chunks))
        self.assertEqual("".join(chunks), explanation.text)
        self.assertIn("P = VI = I²R", explanation.text)  # 来自工具结果的公式
        summary = teacher.last_tool_summary or {}
        self.assertTrue(summary["ungrounded_detected"])
        self.assertEqual(summary["fallback"], "ungrounded")
        self.assertTrue(summary["fallback_used"])
        self.assertTrue(summary["grounded"])
        self.assertTrue(summary["formula_used"])
        self.assertEqual(summary["steps"], 2)

    def test_extra_tool_calls_ignored_at_most_one_tool_call(self) -> None:
        response = LLMResponse(
            text="",
            model="fake-tools-model",
            usage=_usage(),
            finish_reason="tool_calls",
            tool_calls=[
                ToolCall(id="c1", name="lookup_formula", arguments='{"topic":"power"}'),
                ToolCall(id="c2", name="lookup_formula", arguments='{"topic":"energy"}'),
            ],
        )
        provider = ToolFakeProvider(
            plan_response=response,
            chunks=["根据公式 P = VI = I²R 解释。"],
        )
        teacher, _explanation, _chunks, traces = self._run(provider)
        summary = teacher.last_tool_summary or {}
        self.assertEqual(summary["tool_calls_requested"], 2)
        self.assertEqual(summary["extra_tool_calls"], 1)
        self.assertEqual(summary["tool_names"], ["lookup_formula"])
        self.assertEqual(summary["steps"], 2)
        self.assertEqual(len([e for e in traces if e["type"] == "tool_call"]), 1)
        final_req = provider.stream_calls[0]
        self.assertEqual(len(final_req.messages[-2]["tool_calls"]), 1)

    def test_planning_llm_error_falls_back_to_tool_free_stream(self) -> None:
        provider = ToolFakeProvider(
            plan_response=self._plan_tool_call(),
            plan_error=LLMError("plan unavailable", retryable=False),
            chunks=["fallback stream ", "W (kWh) = P (kW) × t (h)"],
        )
        teacher, explanation, chunks, _traces = self._run(
            provider, material=self._material(with_equations=True)
        )
        self.assertEqual(explanation.text, "fallback stream W (kWh) = P (kW) × t (h)")
        self.assertEqual(chunks, provider.chunks)
        self.assertEqual(len(provider.stream_calls), 1)
        summary = teacher.last_tool_summary or {}
        self.assertEqual(summary["fallback"], "plan_error")
        self.assertTrue(summary["fallback_used"])
        self.assertLessEqual(summary["steps"], 2)

    def test_provider_without_tools_falls_back_to_existing_stream(self) -> None:
        provider = NoToolsFakeProvider()
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        teacher = LLMTeacher(gateway)
        chunks: list[str] = []
        explanation = teacher.explain_stream(
            {"id": 8, "title": "Energy"},
            self._material(),
            {"trace_id": "tr-no-tools"},
            0,
            chunks.append,
        )
        self.assertEqual(explanation.text, "无工具流式讲解。")
        self.assertEqual(chunks, ["无工具流式讲解。"])
        self.assertEqual(len(provider.complete_calls), 0)
        self.assertEqual(len(provider.stream_calls), 1)
        summary = teacher.last_tool_summary or {}
        self.assertFalse(summary.get("enabled"))
        self.assertEqual(summary.get("reason"), "provider_unsupported")
        self.assertFalse(any(e.get("type") == "explain_tool_summary" for e in traces))

    def test_env_and_ctor_flags_disable_tool_slice(self) -> None:
        provider = ToolFakeProvider(
            plan_response=self._plan_tool_call(),
            chunks=["normal stream"],
        )
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        with patch.dict(os.environ, {"LLM_EXPLAIN_TOOLS": "0"}, clear=False):
            teacher = LLMTeacher(gateway)
            chunks: list[str] = []
            explanation = teacher.explain_stream(
                {"id": 8, "title": "Energy"},
                self._material(),
                {"trace_id": "tr-disabled"},
                0,
                chunks.append,
            )
        self.assertEqual(explanation.text, "normal stream")
        self.assertEqual(len(provider.complete_calls), 0)
        self.assertEqual(len(provider.stream_calls), 1)
        self.assertFalse((teacher.last_tool_summary or {}).get("enabled"))
        self.assertEqual((teacher.last_tool_summary or {}).get("reason"), "disabled")

        # 显式参数优先于 env
        with patch.dict(os.environ, {"LLM_EXPLAIN_TOOLS": "0"}, clear=False):
            teacher_on = LLMTeacher(gateway, explain_tools=True)
            self.assertTrue(teacher_on.explain_tools)
            chunks2: list[str] = []
            teacher_on.explain_stream(
                {"id": 8, "title": "Energy"},
                self._material(),
                {"trace_id": "tr-on", "db_path": str(self.template_db)},
                0,
                chunks2.append,
            )
            self.assertEqual(len(provider.complete_calls), 1)
            self.assertEqual(len(provider.stream_calls), 2)


class PromptAndGroundingTest(unittest.TestCase):
    def test_tool_prompt_loaded_only_when_enabled(self) -> None:
        without = compose_explain_prompt("physics", 0)
        self.assertNotIn("lookup_formula", without)
        prompts = load_explain_prompts("physics", 0, explain_tools=True)
        self.assertIn("tools", prompts)
        self.assertIn("lookup_formula", prompts["tools"])
        self.assertIn("不要调用", prompts["tools"])
        self.assertIn("English（中文）", prompts["tools"])
        with_tools = compose_explain_prompt("physics", 0, explain_tools=True)
        self.assertIn("lookup_formula", with_tools)
        self.assertLess(with_tools.index("标准讲法"), with_tools.index("lookup_formula"))

    def test_grounding_normalizes_formula_variants_and_flags_foreign(self) -> None:
        allowed = ["P = VI = I²R", "W (kWh) = P (kW) × t (h)"]
        self.assertTrue(check_grounding("由 P = V × I 可得功率。", allowed)["grounded"])
        self.assertTrue(check_grounding("由 P = I²R 可得。", allowed)["formula_used"])
        # 去掉括号单位标注的等价写法也算 grounded
        unit_variant = check_grounding("电能 W = P × t。", allowed)
        self.assertTrue(unit_variant["grounded"])
        self.assertTrue(unit_variant["formula_used"])
        foreign = check_grounding("由公式 E = mc² 可得。", allowed)
        self.assertFalse(foreign["grounded"])
        self.assertTrue(foreign["ungrounded_formulas"])
        no_formula = check_grounding("这是概念说明。", allowed)
        self.assertTrue(no_formula["grounded"])
        self.assertFalse(no_formula["formula_used"])
        self.assertFalse(
            check_grounding("这是概念说明。", allowed, require_formula=True)["grounded"]
        )


if __name__ == "__main__":
    unittest.main()
