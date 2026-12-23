"""LLM 边界测试：OpenAI 兼容 provider、Gateway、Teacher/Grader/Planner。"""
from __future__ import annotations

import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator
from unittest.mock import patch

import httpx

from domain.enums import Verdict
from llm import (
    LLMError,
    LLMGateway,
    LLMGrader,
    LLMPlanner,
    LLMRequest,
    LLMResponse,
    LLMTeacher,
    LLMUsage,
    OpenAICompatibleProvider,
    build_llm_components,
)
from llm.pricing import (
    PRICE_TABLE_RMB_PER_1M,
    canonical_model,
    compute_cost_rmb,
    is_peak,
    price_period,
)
from runtime.teaching.contracts import GradeResult
from runtime.teaching.events import EventType


class FakeProvider:
    provider_name = "fake"
    model = "fake-model"

    def __init__(
        self,
        *,
        text: str = "ok",
        chunks: list[str] | None = None,
        fail_times: int = 0,
        retryable: bool = True,
        usage: LLMUsage | None = None,
        stream_usage: LLMUsage | None = None,
        stream_finish_reason: str | None = None,
    ) -> None:
        self.text = text
        self.chunks = chunks or [text]
        self.fail_times = fail_times
        self.retryable = retryable
        self.usage = usage
        self.stream_usage = stream_usage
        self.stream_finish_reason = stream_finish_reason
        self.last_stream_finish_reason: str | None = None
        self.last_stream_usage: LLMUsage | None = None
        self.complete_calls: list[LLMRequest] = []
        self.stream_calls: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.complete_calls.append(request)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise LLMError("boom", retryable=self.retryable)
        return LLMResponse(
            text=self.text,
            model=self.model,
            usage=self.usage
            or LLMUsage(prompt_tokens=3, completion_tokens=2, total_tokens=5),
        )

    def stream(self, request: LLMRequest) -> Iterator[str]:
        self.stream_calls.append(request)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise LLMError("boom", retryable=self.retryable)
        for chunk in self.chunks:
            yield chunk
        self.last_stream_finish_reason = self.stream_finish_reason
        self.last_stream_usage = self.stream_usage


class PricingTest(unittest.TestCase):
    OFF_PEAK_ENV = {"LLM_PRICE_PERIOD": "off_peak"}
    PEAK_ENV = {"LLM_PRICE_PERIOD": "peak"}

    def test_price_table_rmb_prices(self) -> None:
        flash = PRICE_TABLE_RMB_PER_1M["deepseek-flash"]
        self.assertEqual(
            flash["off_peak"],
            {"cache_hit_input": 0.02, "cache_miss_input": 1.0, "output": 4.0},
        )
        self.assertEqual(
            flash["peak"],
            {"cache_hit_input": 0.04, "cache_miss_input": 2.0, "output": 8.0},
        )

    def test_price_period_utc_boundaries_weekdays_and_weekends(self) -> None:
        monday = datetime(2026, 12, 21, tzinfo=timezone.utc)
        self.assertEqual(monday.weekday(), 0)
        cases = [
            (0, 59, "off_peak"),
            (1, 0, "peak"),
            (3, 59, "peak"),
            (4, 0, "off_peak"),
            (5, 59, "off_peak"),
            (6, 0, "peak"),
            (9, 59, "peak"),
            (10, 0, "off_peak"),
            (23, 59, "off_peak"),
        ]
        for hour, minute, expected in cases:
            at = monday.replace(
                hour=hour,
                minute=minute,
                second=59 if minute == 59 else 0,
            )
            self.assertEqual(price_period(at, env={}), expected, (hour, minute))
            self.assertEqual(is_peak(at, env={}), expected == "peak")
        saturday = datetime(2026, 12, 26, 2, 0, tzinfo=timezone.utc)
        sunday = datetime(2026, 12, 27, 7, 0, tzinfo=timezone.utc)
        self.assertEqual(saturday.weekday(), 5)
        self.assertEqual(sunday.weekday(), 6)
        self.assertEqual(price_period(saturday, env={}), "off_peak")
        self.assertEqual(price_period(sunday, env={}), "off_peak")
        # naive datetime 视为 UTC；非 UTC 时区先换算到 UTC。
        self.assertEqual(price_period(datetime(2026, 12, 21, 2, 0), env={}), "peak")
        beijing_10am = datetime(
            2026, 12, 21, 10, 0, tzinfo=timezone(timedelta(hours=8))
        )  # 02:00 UTC
        self.assertEqual(price_period(beijing_10am, env={}), "peak")

    def test_price_period_env_override(self) -> None:
        off_peak_time = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        peak_time = datetime(2026, 12, 21, 2, 0, tzinfo=timezone.utc)
        self.assertEqual(
            price_period(off_peak_time, env={"LLM_PRICE_PERIOD": "peak"}), "peak"
        )
        self.assertEqual(
            price_period(peak_time, env={"LLM_PRICE_PERIOD": "off_peak"}), "off_peak"
        )
        self.assertEqual(
            price_period(peak_time, env={"LLM_PRICE_PERIOD": "off-peak"}), "off_peak"
        )
        self.assertEqual(
            price_period(off_peak_time, env={"LLM_PRICE_PERIOD": "auto"}), "off_peak"
        )
        self.assertEqual(
            price_period(peak_time, env={"LLM_PRICE_PERIOD": "bogus"}), "peak"
        )
        with patch.dict(os.environ, {"LLM_PRICE_PERIOD": "off_peak"}, clear=False):
            self.assertEqual(price_period(peak_time), "off_peak")

    def test_compute_cost_rmb_cache_hit_miss_off_peak_and_peak(self) -> None:
        off_peak = compute_cost_rmb(
            "deepseek-flash",
            100,
            10,
            cache_hit_tokens=60,
            cache_miss_tokens=40,
            env=self.OFF_PEAK_ENV,
        )
        peak = compute_cost_rmb(
            "deepseek-flash",
            100,
            10,
            cache_hit_tokens=60,
            cache_miss_tokens=40,
            env=self.PEAK_ENV,
        )
        # (60*0.02 + 40*1.00 + 10*4.00) / 1e6 = 81.2 / 1e6 RMB
        self.assertAlmostEqual(off_peak, 0.0000812, places=12)
        # 峰值价格翻倍。
        self.assertAlmostEqual(peak, 0.0001624, places=12)
        self.assertAlmostEqual(peak, off_peak * 2, places=12)

    def test_compute_cost_rmb_cache_field_fallbacks(self) -> None:
        # 未提供缓存字段：全部 prompt tokens 按 cache miss 计费。
        self.assertAlmostEqual(
            compute_cost_rmb(
                "deepseek-flash", 100, 10, env=self.OFF_PEAK_ENV
            ),
            0.00014,
            places=12,
        )
        # 仅提供 hit：miss = prompt_tokens - hit。
        self.assertAlmostEqual(
            compute_cost_rmb(
                "deepseek-flash",
                100,
                10,
                cache_hit_tokens=60,
                env=self.OFF_PEAK_ENV,
            ),
            0.0000812,
            places=12,
        )
        # 仅提供 miss：hit = prompt_tokens - miss。
        self.assertAlmostEqual(
            compute_cost_rmb(
                "deepseek-flash",
                100,
                10,
                cache_miss_tokens=40,
                env=self.OFF_PEAK_ENV,
            ),
            0.0000812,
            places=12,
        )
        # 两者都提供但不足 prompt_tokens：差额按 cache miss 计。
        self.assertAlmostEqual(
            compute_cost_rmb(
                "deepseek-flash",
                100,
                0,
                cache_hit_tokens=20,
                cache_miss_tokens=30,
                env=self.OFF_PEAK_ENV,
            ),
            (20 * 0.02 + 80 * 1.0) / 1_000_000,
            places=12,
        )
        # 极小成本不被四舍五入抹掉。
        tiny = compute_cost_rmb(
            "deepseek-flash",
            1,
            0,
            cache_hit_tokens=1,
            env=self.OFF_PEAK_ENV,
        )
        self.assertIsNotNone(tiny)
        assert tiny is not None
        self.assertAlmostEqual(tiny, 0.00000002, places=12)
        self.assertGreater(tiny, 0)

    def test_compute_cost_rmb_model_aliases_and_unknown(self) -> None:
        expected = compute_cost_rmb(
            "deepseek-flash",
            120,
            30,
            cache_hit_tokens=20,
            env=self.OFF_PEAK_ENV,
        )
        for alias in (
            "deepseek-v4.1-flash",
            "deepseek-v4-flash",
            "deepseek-v4.1-flash-1214",
            "DeepSeek-Flash",
            "deepseek-flash-1214",
        ):
            self.assertEqual(canonical_model(alias), "deepseek-flash", alias)
            self.assertAlmostEqual(
                compute_cost_rmb(
                    alias,
                    120,
                    30,
                    cache_hit_tokens=20,
                    env=self.OFF_PEAK_ENV,
                ),
                expected,
                places=12,
                msg=alias,
            )
        self.assertIsNone(canonical_model("deepseek-chat"))
        self.assertIsNone(
            compute_cost_rmb("deepseek-chat", 10, 5, env=self.OFF_PEAK_ENV)
        )
        self.assertIsNone(
            compute_cost_rmb("gpt-4o-mini", 10, 5, env=self.OFF_PEAK_ENV)
        )
        self.assertIsNone(compute_cost_rmb("", 10, 5, env=self.OFF_PEAK_ENV))

    def test_compute_cost_rmb_uses_at_utc_peak_windows(self) -> None:
        peak = compute_cost_rmb(
            "deepseek-flash",
            100,
            10,
            cache_hit_tokens=60,
            cache_miss_tokens=40,
            at_utc=datetime(2026, 12, 21, 2, 0, tzinfo=timezone.utc),
            env={},
        )
        off_peak = compute_cost_rmb(
            "deepseek-flash",
            100,
            10,
            cache_hit_tokens=60,
            cache_miss_tokens=40,
            at_utc=datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc),
            env={},
        )
        self.assertAlmostEqual(peak, 0.0001624, places=12)
        self.assertAlmostEqual(off_peak, 0.0000812, places=12)

    def test_llm_usage_cache_field_defaults(self) -> None:
        usage = LLMUsage(prompt_tokens=1, cost_rmb=0.1)
        self.assertEqual(usage.cache_hit_tokens, 0)
        self.assertEqual(usage.cache_miss_tokens, 0)
        positional = LLMUsage(1, 2, 3, 0.4)
        self.assertEqual(positional.cost_rmb, 0.4)
        self.assertEqual(positional.cache_hit_tokens, 0)
        self.assertEqual(positional.cache_miss_tokens, 0)


class OpenAICompatTest(unittest.TestCase):
    def test_complete_request_and_response(self) -> None:
        seen: list[httpx.Request] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            return httpx.Response(
                200,
                json={
                    "model": "deepseek-chat",
                    "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
                },
            )

        provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.deepseek.com",
            model="deepseek-chat",
            transport=httpx.MockTransport(handler),
        )
        response = provider.complete(
            LLMRequest(messages=[{"role": "user", "content": "hello"}])
        )
        self.assertEqual(response.text, "hi")
        self.assertEqual(response.usage.total_tokens, 6)
        self.assertEqual(seen[0].url.path, "/chat/completions")
        self.assertEqual(seen[0].headers["authorization"], "Bearer k")
        body = json.loads(seen[0].content)
        self.assertEqual(body["model"], "deepseek-chat")
        self.assertFalse(body["stream"])

    def test_stream_sse(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=(
                    'data: {"choices":[{"delta":{"content":"hel"}}]}\n\n'
                    'data: {"choices":[{"delta":{"content":"lo"}}]}\n\n'
                    "data: [DONE]\n\n"
                ),
                headers={"content-type": "text/event-stream"},
            )

        provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            transport=httpx.MockTransport(handler),
        )
        chunks = list(
            provider.stream(
                LLMRequest(messages=[{"role": "user", "content": "hi"}])
            )
        )
        self.assertEqual(chunks, ["hel", "lo"])

    def test_error_status_is_retryable_for_5xx(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503, text="down")

        provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            transport=httpx.MockTransport(handler),
        )
        with self.assertRaises(LLMError) as ctx:
            provider.complete(LLMRequest(messages=[]))
        self.assertTrue(ctx.exception.retryable)
        self.assertEqual(ctx.exception.status_code, 503)

    def test_complete_deepseek_usage_cache_fields_and_cost_rmb(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "model": "deepseek-flash",
                    "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": 100,
                        "completion_tokens": 10,
                        "total_tokens": 110,
                        "prompt_cache_hit_tokens": 60,
                        "prompt_cache_miss_tokens": 40,
                    },
                },
            )

        provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.deepseek.com",
            # 请求/self.model 不是计费模型时，优先按响应 model 计费。
            model="deepseek-chat",
            transport=httpx.MockTransport(handler),
        )
        with patch.dict(os.environ, {"LLM_PRICE_PERIOD": "off_peak"}, clear=False):
            response = provider.complete(
                LLMRequest(messages=[{"role": "user", "content": "hello"}])
            )
        self.assertEqual(response.usage.cache_hit_tokens, 60)
        self.assertEqual(response.usage.cache_miss_tokens, 40)
        self.assertAlmostEqual(response.usage.cost_rmb or 0.0, 0.0000812, places=12)

    def test_complete_nested_cached_tokens_and_unknown_model_cost(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "model": "deepseek-v4.1-flash",
                    "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": 100,
                        "completion_tokens": 0,
                        "total_tokens": 100,
                        "prompt_tokens_details": {"cached_tokens": 50},
                    },
                },
            )

        provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.deepseek.com",
            model="deepseek-v4.1-flash",
            transport=httpx.MockTransport(handler),
        )
        with patch.dict(os.environ, {"LLM_PRICE_PERIOD": "off_peak"}, clear=False):
            response = provider.complete(LLMRequest(messages=[]))
        self.assertEqual(response.usage.cache_hit_tokens, 50)
        self.assertEqual(response.usage.cache_miss_tokens, 50)
        # (50*0.02 + 50*1.00) / 1e6 = 51 / 1e6 RMB
        self.assertAlmostEqual(response.usage.cost_rmb or 0.0, 0.000051, places=12)

        def unknown_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "model": "gpt-4o-mini",
                    "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": 7,
                        "completion_tokens": 2,
                        "total_tokens": 9,
                    },
                },
            )

        unknown_provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.openai.com/v1",
            model="gpt-4o-mini",
            transport=httpx.MockTransport(unknown_handler),
        )
        unknown = unknown_provider.complete(LLMRequest(messages=[]))
        self.assertIsNone(unknown.usage.cost_rmb)
        self.assertEqual(unknown.usage.cache_hit_tokens, 0)
        self.assertEqual(unknown.usage.cache_miss_tokens, 7)

    def test_stream_deepseek_usage_cache_fields_and_cost_rmb_in_trace(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=(
                    'data: {"model":"deepseek-flash","choices":[{"delta":{"content":"hi"}}]}\n\n'
                    'data: {"model":"deepseek-flash","choices":[],"usage":'
                    '{"prompt_tokens":100,"completion_tokens":10,"total_tokens":110,'
                    '"prompt_cache_hit_tokens":60,"prompt_cache_miss_tokens":40}}\n\n'
                    'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                    "data: [DONE]\n\n"
                ),
                headers={"content-type": "text/event-stream"},
            )

        provider = OpenAICompatibleProvider(
            api_key="k",
            base_url="https://api.deepseek.com",
            model="deepseek-chat",
            transport=httpx.MockTransport(handler),
        )
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        got: list[str] = []
        with patch.dict(os.environ, {"LLM_PRICE_PERIOD": "off_peak"}, clear=False):
            response = gateway.stream(
                LLMRequest(messages=[], metadata={"purpose": "explain"}),
                got.append,
            )
        self.assertEqual(got, ["hi"])
        self.assertEqual(response.usage.cache_hit_tokens, 60)
        self.assertEqual(response.usage.cache_miss_tokens, 40)
        self.assertAlmostEqual(response.usage.cost_rmb or 0.0, 0.0000812, places=12)
        self.assertEqual(provider.last_stream_usage, response.usage)
        trace = traces[-1]
        self.assertAlmostEqual(trace["cost_rmb"], 0.0000812, places=12)
        self.assertEqual(trace["cache_hit_tokens"], 60)
        self.assertEqual(trace["cache_miss_tokens"], 40)

    def test_env_supports_openai_names(self) -> None:
        env = {
            "LLM_API_KEY": "",
            "OPENAI_API_KEY": "openai-key",
            "LLM_BASE_URL": "",
            "OPENAI_BASE_URL": "https://api.openai.com/v1",
            "LLM_MODEL": "",
            "OPENAI_MODEL": "gpt-4o-mini",
        }
        with patch.dict(os.environ, env, clear=False):
            provider = OpenAICompatibleProvider.from_env()
        self.assertEqual(provider.api_key, "openai-key")
        self.assertEqual(provider.base_url, "https://api.openai.com/v1")
        self.assertEqual(provider.model, "gpt-4o-mini")


class GatewayTest(unittest.TestCase):
    def test_retry_and_trace(self) -> None:
        traces: list[dict[str, Any]] = []
        provider = FakeProvider(text="done", fail_times=1)
        gateway = LLMGateway(
            provider,
            max_retries=1,
            retry_delay_s=0,
            trace_sink=traces.append,
        )
        response = gateway.complete(LLMRequest(messages=[]))
        self.assertEqual(response.text, "done")
        self.assertEqual(len(provider.complete_calls), 2)
        self.assertEqual(len(traces), 2)
        self.assertIn("error", traces[0])
        self.assertEqual(traces[-1]["completion_tokens"], 2)

    def test_fallback_provider(self) -> None:
        primary = FakeProvider(fail_times=2, retryable=True)
        fallback = FakeProvider(text="fallback")
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(
            primary,
            fallback_provider=fallback,
            max_retries=1,
            retry_delay_s=0,
            trace_sink=traces.append,
        )
        response = gateway.complete(LLMRequest(messages=[]))
        self.assertEqual(response.text, "fallback")
        self.assertTrue(traces[-1]["fallback"])

    def test_stream_and_json_fence(self) -> None:
        provider = FakeProvider(text='```json\n{"a": 1}\n```')
        gateway = LLMGateway(provider, retry_delay_s=0)
        data, response = gateway.complete_json(LLMRequest(messages=[]))
        self.assertEqual(data, {"a": 1})
        self.assertIn("a", response.text)

    def test_stream_chunks(self) -> None:
        provider = FakeProvider(chunks=["a", "b"])
        gateway = LLMGateway(provider, retry_delay_s=0)
        got: list[str] = []
        response = gateway.stream(LLMRequest(messages=[]), got.append)
        self.assertEqual(got, ["a", "b"])
        self.assertEqual(response.text, "ab")

    def test_stream_error_after_chunks_does_not_replay_fallback(self) -> None:
        class MidStreamProvider(FakeProvider):
            def stream(self, request: LLMRequest):
                yield "partial"
                raise LLMError("blip", retryable=True)

        fallback = FakeProvider(chunks=["fallback"])
        gateway = LLMGateway(
            MidStreamProvider(),
            fallback_provider=fallback,
            retry_delay_s=0,
        )
        got: list[str] = []
        response = gateway.stream(LLMRequest(messages=[]), got.append)
        self.assertEqual(got, ["partial"])
        self.assertEqual(response.text, "partial")
        self.assertEqual(response.finish_reason, "stream_error")


class GatewayTraceAndCostCapTest(unittest.TestCase):
    def test_complete_trace_includes_cost_rmb_and_cache_tokens(self) -> None:
        usage = LLMUsage(
            prompt_tokens=10,
            completion_tokens=2,
            total_tokens=12,
            cost_rmb=0.0003,
            cache_hit_tokens=4,
            cache_miss_tokens=6,
        )
        provider = FakeProvider(usage=usage)
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        response = gateway.complete(
            LLMRequest(
                messages=[],
                metadata={"purpose": "explain", "trace_id": "tr-complete"},
            )
        )
        self.assertEqual(response.usage.cost_rmb, 0.0003)
        trace = traces[-1]
        self.assertEqual(trace["mode"], "complete")
        self.assertEqual(trace["purpose"], "explain")
        self.assertEqual(trace["trace_id"], "tr-complete")
        self.assertEqual(trace["cost_rmb"], 0.0003)
        self.assertEqual(trace["cache_hit_tokens"], 4)
        self.assertEqual(trace["cache_miss_tokens"], 6)
        self.assertEqual(gateway.spent_cost_rmb, 0.0003)
        self.assertIsNone(gateway.remaining_cost_rmb)

    def test_stream_trace_includes_cost_rmb_and_cache_tokens(self) -> None:
        usage = LLMUsage(
            prompt_tokens=20,
            completion_tokens=5,
            total_tokens=25,
            cost_rmb=0.00042,
            cache_hit_tokens=15,
            cache_miss_tokens=5,
        )
        provider = FakeProvider(
            chunks=["a", "b"],
            stream_usage=usage,
            stream_finish_reason="stop",
        )
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        got: list[str] = []
        response = gateway.stream(
            LLMRequest(
                messages=[],
                metadata={"purpose": "explain", "trace_id": "tr-stream"},
            ),
            got.append,
        )
        self.assertEqual(got, ["a", "b"])
        self.assertEqual(response.usage.cost_rmb, 0.00042)
        trace = traces[-1]
        self.assertEqual(trace["mode"], "stream")
        self.assertEqual(trace["purpose"], "explain")
        self.assertEqual(trace["trace_id"], "tr-stream")
        self.assertEqual(trace["cost_rmb"], 0.00042)
        self.assertEqual(trace["cache_hit_tokens"], 15)
        self.assertEqual(trace["cache_miss_tokens"], 5)
        self.assertEqual(trace["finish_reason"], "stop")
        self.assertEqual(gateway.spent_cost_rmb, 0.00042)

    def test_complete_json_parse_failure_emits_trace(self) -> None:
        provider = FakeProvider(text="this is not json")
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        request = LLMRequest(
            messages=[{"role": "user", "content": "SECRET_PROMPT_TEXT"}],
            metadata={
                "purpose": "explain_plan",
                "trace_id": "tr-parse",
                "prompt_hash": "abc123",
            },
        )
        with self.assertRaises(LLMError) as ctx:
            gateway.complete_json(request)
        self.assertFalse(ctx.exception.retryable)
        self.assertIn("JSON 解析失败", str(ctx.exception))
        parse_events = [
            event for event in traces if event.get("type") == "llm_parse_error"
        ]
        self.assertEqual(len(parse_events), 1)
        event = parse_events[0]
        self.assertEqual(event["provider"], "fake")
        self.assertEqual(event["model"], "fake-model")
        self.assertEqual(event["trace_id"], "tr-parse")
        self.assertEqual(event["purpose"], "explain_plan")
        self.assertEqual(event["prompt_hash"], "abc123")
        self.assertFalse(event["retryable"])
        self.assertIn("JSON", event["error"])
        self.assertNotIn("SECRET_PROMPT_TEXT", json.dumps(event, ensure_ascii=False))
        self.assertEqual(traces[0]["type"], "llm_call")

    def test_complete_json_non_object_emits_trace(self) -> None:
        provider = FakeProvider(text="[1, 2]")
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        with self.assertRaises(LLMError):
            gateway.complete_json(
                LLMRequest(
                    messages=[],
                    metadata={"purpose": "judge", "trace_id": "tr-obj"},
                )
            )
        event = traces[-1]
        self.assertEqual(event["type"], "llm_parse_error")
        self.assertEqual(event["purpose"], "judge")
        self.assertEqual(event["trace_id"], "tr-obj")
        self.assertFalse(event["retryable"])
        self.assertIn("object", event["error"])

    def test_cost_cap_blocks_next_complete_before_provider_call(self) -> None:
        usage = LLMUsage(
            prompt_tokens=10,
            completion_tokens=5,
            total_tokens=15,
            cost_rmb=0.1,
        )
        provider = FakeProvider(usage=usage)
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(
            provider,
            retry_delay_s=0,
            trace_sink=traces.append,
            max_cost_rmb=0.1,
        )
        self.assertEqual(gateway.max_cost_rmb, 0.1)
        self.assertEqual(gateway.remaining_cost_rmb, 0.1)
        response = gateway.complete(
            LLMRequest(
                messages=[],
                metadata={"purpose": "explain_plan", "trace_id": "tr-1"},
            )
        )
        self.assertEqual(response.usage.cost_rmb, 0.1)
        self.assertEqual(gateway.spent_cost_rmb, 0.1)
        self.assertEqual(gateway.remaining_cost_rmb, 0.0)
        with self.assertRaises(LLMError) as ctx:
            gateway.complete(
                LLMRequest(
                    messages=[],
                    metadata={"purpose": "explain", "trace_id": "tr-2"},
                )
            )
        self.assertIn("cost cap exceeded", str(ctx.exception))
        self.assertFalse(ctx.exception.retryable)
        self.assertEqual(len(provider.complete_calls), 1)
        cap_events = [
            event for event in traces if event.get("type") == "cost_cap_exceeded"
        ]
        self.assertEqual(len(cap_events), 1)
        event = cap_events[0]
        self.assertEqual(event["spent_rmb"], 0.1)
        self.assertEqual(event["cap_rmb"], 0.1)
        self.assertEqual(event["trace_id"], "tr-2")
        self.assertEqual(event["purpose"], "explain")

    def test_cost_cap_blocks_stream_and_counts_stream_cost(self) -> None:
        usage = LLMUsage(
            prompt_tokens=2,
            completion_tokens=3,
            total_tokens=5,
            cost_rmb=0.05,
        )
        provider = FakeProvider(
            chunks=["a"],
            stream_usage=usage,
            stream_finish_reason="stop",
        )
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(
            provider,
            retry_delay_s=0,
            trace_sink=traces.append,
            max_cost_rmb=0.05,
        )
        gateway.stream(LLMRequest(messages=[]), lambda _: None)
        self.assertEqual(gateway.spent_cost_rmb, 0.05)
        self.assertEqual(gateway.remaining_cost_rmb, 0.0)
        with self.assertRaises(LLMError):
            gateway.stream(
                LLMRequest(
                    messages=[],
                    metadata={"purpose": "explain", "trace_id": "tr-cap"},
                ),
                lambda _: None,
            )
        self.assertEqual(len(provider.stream_calls), 1)
        event = [
            item
            for item in traces
            if item.get("type") == "cost_cap_exceeded"
        ][-1]
        self.assertEqual(event["mode"], "stream")
        self.assertEqual(event["spent_rmb"], 0.05)
        self.assertEqual(event["cap_rmb"], 0.05)
        self.assertEqual(event["trace_id"], "tr-cap")
        self.assertEqual(event["purpose"], "explain")

    def test_cost_cap_counts_fallback_cost_and_retries(self) -> None:
        primary = FakeProvider(fail_times=2, retryable=True)
        fallback_usage = LLMUsage(
            prompt_tokens=5,
            completion_tokens=5,
            total_tokens=10,
            cost_rmb=0.2,
        )
        fallback = FakeProvider(text="fallback", usage=fallback_usage)
        gateway = LLMGateway(
            primary,
            fallback_provider=fallback,
            max_retries=1,
            retry_delay_s=0,
            max_cost_rmb=0.2,
        )
        response = gateway.complete(
            LLMRequest(
                messages=[],
                metadata={"purpose": "explain", "trace_id": "tr-f"},
            )
        )
        self.assertEqual(response.text, "fallback")
        self.assertEqual(len(primary.complete_calls), 2)
        self.assertEqual(len(fallback.complete_calls), 1)
        self.assertEqual(gateway.spent_cost_rmb, 0.2)
        with self.assertRaises(LLMError):
            gateway.complete(LLMRequest(messages=[]))
        self.assertEqual(len(fallback.complete_calls), 1)
        self.assertEqual(gateway.spent_cost_rmb, 0.2)

    def test_unknown_cost_not_counted_toward_cap(self) -> None:
        provider = FakeProvider(
            usage=LLMUsage(
                prompt_tokens=1,
                completion_tokens=1,
                total_tokens=2,
                cost_rmb=None,
            )
        )
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(
            provider,
            retry_delay_s=0,
            trace_sink=traces.append,
            max_cost_rmb=0.0001,
        )
        gateway.complete(LLMRequest(messages=[]))
        gateway.complete(LLMRequest(messages=[]))
        self.assertEqual(gateway.spent_cost_rmb, 0.0)
        self.assertEqual(gateway.remaining_cost_rmb, 0.0001)
        self.assertEqual(len(provider.complete_calls), 2)
        self.assertFalse(
            any(event.get("type") == "cost_cap_exceeded" for event in traces)
        )

    def test_gateway_and_factory_read_max_cost_rmb_env(self) -> None:
        provider = FakeProvider(
            usage=LLMUsage(
                prompt_tokens=1,
                completion_tokens=1,
                total_tokens=2,
                cost_rmb=0.002,
            )
        )
        traces: list[dict[str, Any]] = []
        with patch.dict(os.environ, {"LLM_MAX_COST_RMB": "0.001"}, clear=False):
            components = build_llm_components(
                provider=provider,
                trace_sink=traces.append,
                retry_delay_s=0,
            )
            self.assertEqual(components.gateway.max_cost_rmb, 0.001)
            components.gateway.complete(LLMRequest(messages=[]))
            with self.assertRaises(LLMError) as ctx:
                components.gateway.complete(
                    LLMRequest(
                        messages=[],
                        metadata={"trace_id": "tr-cap", "purpose": "explain"},
                    )
                )
            self.assertIn("cost cap exceeded", str(ctx.exception))
            self.assertEqual(len(provider.complete_calls), 1)
            self.assertEqual(components.gateway.spent_cost_rmb, 0.002)
            event = [
                item
                for item in traces
                if item.get("type") == "cost_cap_exceeded"
            ][-1]
            self.assertEqual(event["spent_rmb"], 0.002)
            self.assertEqual(event["cap_rmb"], 0.001)
            explicit = build_llm_components(provider=provider, max_cost_rmb=0.5)
            self.assertEqual(explicit.gateway.max_cost_rmb, 0.5)
        with patch.dict(
            os.environ, {"LLM_MAX_COST_RMB": "not-a-number"}, clear=False
        ):
            gateway = LLMGateway(FakeProvider())
        self.assertIsNone(gateway.max_cost_rmb)

    def test_cost_cap_respected_by_grader_fallback(self) -> None:
        provider = FakeProvider(
            text=json.dumps({"verdict": "correct", "score": 1.0, "detail": "ok"}),
            usage=LLMUsage(
                prompt_tokens=1,
                completion_tokens=1,
                total_tokens=2,
                cost_rmb=1.0,
            ),
        )
        gateway = LLMGateway(provider, retry_delay_s=0, max_cost_rmb=1.0)
        grader = LLMGrader(gateway)
        item = {"answer_type": 3, "answer": "heat"}
        first = grader(item, "thermal energy")
        self.assertEqual(first.verdict, int(Verdict.CORRECT))
        second = grader(item, "thermal energy")
        self.assertEqual(second.verdict, int(Verdict.NEEDS_JUDGE))
        self.assertIn("cost cap exceeded", str(second.detail))
        self.assertEqual(len(provider.complete_calls), 1)


class TeacherPlannerGraderTest(unittest.TestCase):
    def _gateway(self, **kwargs: Any) -> LLMGateway:
        return LLMGateway(FakeProvider(**kwargs), retry_delay_s=0)

    def test_teacher_stream_uses_teacher_and_strategy_prompt(self) -> None:
        gateway = self._gateway(chunks=["hello", " world"], text="hello world")
        teacher = LLMTeacher(gateway)
        got: list[str] = []
        explanation = teacher.explain_stream(
            {"id": 1, "title": "Heat"},
            {
                "subject": {"code": "physics"},
                "kp": {"id": 1, "title": "Heat"},
                "blocks": [{"id": 1, "text": "block"}],
                "equations": [],
                "visuals": [],
            },
            {
                "review_timeout": True,
                "memory_pack": {"entries": [{"kind": 0}]},
            },
            1,
            got.append,
        )
        self.assertEqual(explanation.text, "hello world")
        self.assertEqual(got, ["hello", " world"])
        request = gateway.provider.stream_calls[0]  # type: ignore[attr-defined]
        system = request.messages[0]["content"]
        self.assertIn("Physics", system)
        self.assertIn("例题", system)
        self.assertIn("复习时间已到", system)
        self.assertIn("Heat", request.messages[1]["content"])

    def test_teacher_explain_max_tokens_and_feedback_trace(self) -> None:
        gateway = self._gateway(chunks=["hello"], text="hello")
        teacher = LLMTeacher(gateway, explain_max_tokens=4096)
        teacher.explain_stream(
            {"id": 1, "title": "Heat"},
            {"subject": {"code": "physics"}, "kp": {"id": 1}, "blocks": []},
            {},
            0,
            lambda _: None,
        )
        stream_request = gateway.provider.stream_calls[0]  # type: ignore[attr-defined]
        self.assertEqual(stream_request.max_tokens, 4096)
        teacher.feedback(
            {"stem": "q", "answer": "a"},
            "b",
            GradeResult(verdict=1, score=1.0),
            trace_id="trace-42",
        )
        feedback_request = gateway.provider.complete_calls[0]  # type: ignore[attr-defined]
        self.assertEqual(feedback_request.metadata.get("trace_id"), "trace-42")
        self.assertEqual(feedback_request.max_tokens, 1024)

        teacher_small = LLMTeacher(gateway, feedback_max_tokens=777)
        teacher_small.feedback(
            {"stem": "q", "answer": "a"},
            "b",
            GradeResult(verdict=1, score=1.0),
        )
        small_request = gateway.provider.complete_calls[1]  # type: ignore[attr-defined]
        self.assertEqual(small_request.max_tokens, 777)

    def test_followup_stream_uses_configured_token_budget(self) -> None:
        gateway = self._gateway(chunks=["answer"], text="answer")
        teacher = LLMTeacher(gateway)
        teacher.answer_stream(
            "忘记公式了",
            {"title": "Heat"},
            {"subject": {"code": "physics"}},
            {"last_node": "review"},
            lambda _: None,
        )
        request = gateway.provider.stream_calls[0]  # type: ignore[attr-defined]
        self.assertEqual(request.max_tokens, 1024)
        self.assertEqual(request.metadata.get("purpose"), "followup")

        teacher_small = LLMTeacher(gateway, followup_max_tokens=768)
        teacher_small.answer_stream(
            "忘记公式了",
            {"title": "Heat"},
            {"subject": {"code": "physics"}},
            {"last_node": "review"},
            lambda _: None,
        )
        request = gateway.provider.stream_calls[1]  # type: ignore[attr-defined]
        self.assertEqual(request.max_tokens, 768)

    def test_teacher_followup_before_and_after(self) -> None:
        gateway = self._gateway(text="answer")
        teacher = LLMTeacher(gateway)
        text = teacher.answer(
            "why?",
            {"title": "Heat"},
            {"subject": {"code": "physics"}},
            {"last_node": "grade", "last_feedback": "wrong"},
        )
        self.assertEqual(text, "answer")
        request = gateway.provider.complete_calls[0]  # type: ignore[attr-defined]
        system = request.messages[0]["content"]
        self.assertIn("追问", system)

    def test_planner_returns_segments(self) -> None:
        class JsonProvider(FakeProvider):
            def complete(self, request: LLMRequest) -> LLMResponse:
                return LLMResponse(
                    text=json.dumps(
                        {"segments": [{"segment_id": "s1", "block_ids": [1]}]}
                    ),
                    model="fake",
                )

        gateway = LLMGateway(JsonProvider(), retry_delay_s=0)
        segments = LLMPlanner(gateway).plan_segments(
            {"id": 1, "title": "Heat"},
            {"subject": {"code": "physics"}, "blocks": [{"id": 1, "text": "x"}]},
            {},
            0,
        )
        self.assertEqual(segments[0]["segment_id"], "s1")

    def test_planner_max_tokens_default_env_and_param(self) -> None:
        class JsonProvider(FakeProvider):
            def complete(self, request: LLMRequest) -> LLMResponse:
                self.complete_calls.append(request)
                return LLMResponse(
                    text=json.dumps(
                        {"segments": [{"segment_id": "s1", "block_ids": [1]}]}
                    ),
                    model="fake",
                )

        provider = JsonProvider()
        gateway = LLMGateway(provider, retry_delay_s=0)
        kp = {"id": 1, "title": "Heat"}
        material = {
            "subject": {"code": "physics"},
            "blocks": [{"id": 1, "text": "x"}],
        }
        with patch.dict(os.environ, {"LLM_PLAN_MAX_TOKENS": ""}, clear=False):
            default_planner = LLMPlanner(gateway)
        self.assertEqual(default_planner.plan_max_tokens, 4096)
        default_planner.plan_segments(kp, material, {}, 0)
        self.assertEqual(provider.complete_calls[-1].max_tokens, 4096)

        with patch.dict(os.environ, {"LLM_PLAN_MAX_TOKENS": "2048"}, clear=False):
            env_planner = LLMPlanner(gateway)
        self.assertEqual(env_planner.plan_max_tokens, 2048)
        env_planner.plan_segments(kp, material, {}, 0)
        self.assertEqual(provider.complete_calls[-1].max_tokens, 2048)

        with patch.dict(os.environ, {"LLM_PLAN_MAX_TOKENS": "100"}, clear=False):
            min_planner = LLMPlanner(gateway)
        self.assertEqual(min_planner.plan_max_tokens, 512)

        with patch.dict(os.environ, {"LLM_PLAN_MAX_TOKENS": "bogus"}, clear=False):
            bad_env_planner = LLMPlanner(gateway)
        self.assertEqual(bad_env_planner.plan_max_tokens, 4096)

        explicit_planner = LLMPlanner(gateway, plan_max_tokens=1536)
        self.assertEqual(explicit_planner.plan_max_tokens, 1536)
        explicit_planner.plan_segments(kp, material, {}, 0)
        self.assertEqual(provider.complete_calls[-1].max_tokens, 1536)
        self.assertEqual(
            LLMPlanner(gateway, plan_max_tokens=100).plan_max_tokens, 512
        )

    def test_planner_json_parse_failure_emits_trace(self) -> None:
        provider = FakeProvider(text="not json")
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        planner = LLMPlanner(gateway)
        with self.assertRaises(LLMError):
            planner.plan_segments(
                {"id": 1, "title": "Heat"},
                {"subject": {"code": "physics"}, "blocks": [{"id": 1, "text": "x"}]},
                {"trace_id": "tr-plan"},
                0,
            )
        event = traces[-1]
        self.assertEqual(event["type"], "llm_parse_error")
        self.assertEqual(event["trace_id"], "tr-plan")
        self.assertEqual(event["purpose"], "explain_plan")
        self.assertFalse(event["retryable"])

    def test_numeric_grader(self) -> None:
        gateway = self._gateway()
        grader = LLMGrader(gateway)
        item = {
            "answer_type": 0,
            "answer_spec": {
                "fields": [
                    {"key": "R", "value": 4.0, "tolerance": 0.05},
                    {"key": "P", "value": 36.0, "tolerance": 0.5},
                ]
            },
        }
        ok = grader(item, '{"R":"4.0","P":"36"}')
        self.assertEqual(ok.verdict, 1)
        partial = grader(item, '{"R":"4.0","P":"30"}')
        self.assertEqual(partial.verdict, 3)
        wrong = grader(item, '{"R":"1","P":"1"}')
        self.assertEqual(wrong.verdict, 0)

    def test_short_text_grader_uses_independent_judge_prompt(self) -> None:
        seen: list[LLMRequest] = []

        class JudgeProvider(FakeProvider):
            def complete(self, request: LLMRequest) -> LLMResponse:
                seen.append(request)
                return LLMResponse(
                    text=json.dumps({"verdict": "correct", "score": 1.0, "detail": "ok"}),
                    model="fake",
                )

        grader = LLMGrader(LLMGateway(JudgeProvider(), retry_delay_s=0))
        result = grader(
            {"answer_type": 3, "answer": "heat"},
            "thermal energy",
            trace_id="trace-judge",
        )
        self.assertEqual(result.verdict, 1)
        self.assertEqual(result.score, 1.0)
        system = seen[0].messages[0]["content"]
        self.assertIn("判分器", system)
        self.assertNotIn("物理老师", system)
        self.assertEqual(seen[0].metadata.get("trace_id"), "trace-judge")

    def test_stream_reasoning_empty_length_raises(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=(
                    'data: {"choices":[{"delta":{"reasoning_content":"thinking..."}}]}\n\n'
                    'data: {"choices":[{"delta":{},"finish_reason":"length"}]}\n\n'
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
        with self.assertRaises(LLMError) as ctx:
            list(provider.stream(LLMRequest(messages=[])))
        self.assertIn("reasoning", str(ctx.exception))
        self.assertFalse(ctx.exception.retryable)

    def test_stream_ignores_reasoning_content_and_records_usage(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                content=(
                    'data: {"choices":[{"delta":{"reasoning_content":"secret"}}]}\n\n'
                    'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
                    'data: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7}}\n\n'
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
        traces: list[dict[str, Any]] = []
        gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=traces.append)
        got: list[str] = []
        response = gateway.stream(
            LLMRequest(messages=[], metadata={"purpose": "explain"}),
            got.append,
        )
        self.assertEqual(got, ["hi"])
        self.assertEqual(response.text, "hi")
        self.assertEqual(response.finish_reason, "stop")
        self.assertEqual(response.usage.total_tokens, 7)
        self.assertEqual(traces[-1]["finish_reason"], "stop")
        self.assertEqual(traces[-1]["completion_tokens"], 2)
        self.assertNotIn("secret", "".join(got))



if __name__ == "__main__":
    unittest.main()
