"""LLM 边界测试：OpenAI 兼容 provider、Gateway、Teacher/Grader/Planner。"""
from __future__ import annotations

import json
import os
import unittest
from typing import Any, Iterator
from unittest.mock import patch

import httpx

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
    ) -> None:
        self.text = text
        self.chunks = chunks or [text]
        self.fail_times = fail_times
        self.retryable = retryable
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
            usage=LLMUsage(prompt_tokens=3, completion_tokens=2, total_tokens=5),
        )

    def stream(self, request: LLMRequest) -> Iterator[str]:
        self.stream_calls.append(request)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise LLMError("boom", retryable=self.retryable)
        for chunk in self.chunks:
            yield chunk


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
