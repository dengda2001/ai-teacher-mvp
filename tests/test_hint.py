"""practice hint 回归测试：分级内容、不泄漏答案、fallback、interrupt 图级行为。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Iterator

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.seed import seed_ch23
from domain.enums import EventName, ItemPurpose
from domain.repositories import Repos
from infra.sqlite import open_store
from llm import LLMGateway, LLMRequest, LLMResponse, LLMTeacher
from runtime.teaching.contracts import Explanation, GradeResult, RunContext
from runtime.teaching.graph import GraphDeps, build_graph
from runtime.teaching.hints import (
    fallback_hint,
    hint_leaks_answer,
    public_fields_from_spec,
)
from runtime.teaching.nodes import practice
from runtime.teaching.prompts import load_hint_prompts

NUMERIC_ITEM: dict[str, Any] = {
    "item_version_id": 9,
    "item_id": 9,
    "knowledge_point_id": 1,
    "purpose": 1,
    "stem": "A 12 V supply sends 3.0 A through a heater for 4.0 minutes. "
    "Calculate the resistance, power, and energy transfer.",
    "answer_type": 0,
    "answer": "R = 4.0 Ω; P = 36 W; W = 8640 J.",
    "answer_spec": {
        "type": "numeric",
        "fields": [
            {
                "key": "R",
                "label": "Resistance",
                "value": 4.0,
                "unit": "Ω",
                "tolerance": 0.05,
            },
            {
                "key": "P",
                "label": "Power",
                "value": 36.0,
                "unit": "W",
                "tolerance": 0.5,
            },
            {
                "key": "W",
                "label": "Energy",
                "value": 8640.0,
                "unit": "J",
                "tolerance": 50.0,
            },
        ],
    },
    "solution_steps": [
        "R = V/I = 12/3.0 = 4.0 Ω.",
        "P = VI = 12 × 3.0 = 36 W.",
        "t = 4.0 × 60 = 240 s.",
        "W = Pt = 36 × 240 = 8640 J = 8.64 kJ.",
    ],
}


class FakeItemRepo:
    def __init__(self, items: dict[int, dict[str, Any]]) -> None:
        self.items = items

    def approved_for_kp(
        self, kp_id: int, purpose: ItemPurpose | None = None
    ) -> list[dict[str, Any]]:
        return list(self.items.values())

    def by_version_id(self, item_version_id: int) -> dict[str, Any] | None:
        return self.items.get(item_version_id)


class FakeAnswerRepo:
    def __init__(self) -> None:
        self.calls: list[tuple[int, int, int | None]] = []

    def list_for_kp(
        self, student_id: int, kp_id: int, cycle: int | None = None
    ) -> list[dict[str, Any]]:
        self.calls.append((student_id, kp_id, cycle))
        return []


def make_practice_repos(item: dict[str, Any] | None = None) -> Repos:
    item = item or NUMERIC_ITEM
    return Repos(  # type: ignore[arg-type]
        sessions=None,
        progress=None,
        items=FakeItemRepo({int(item["item_version_id"]): item}),
        content=None,
        answers=FakeAnswerRepo(),
        memory=None,
        events=None,
    )


def make_ctx() -> RunContext:
    return RunContext(
        trace_id="trace-hint",
        thread_id="2:1:10",
        lesson_session_id=10,
        kp_id=1,
        step="practice",
        purpose="practice",
    )


def make_practice_state(**overrides: Any) -> dict[str, Any]:
    state = {
        "student_id": 2,
        "kp_id": 1,
        "cycle": 0,
        "current_item_version_id": None,
        "answer_attempt": 1,
        "hint_level": 0,
        "hint_text": None,
        "submission": None,
        "context_pack": {
            "subject": {"code": "physics"},
            "kp": {"id": 1, "title": "Heat"},
            "practice_items": [{"item_version_id": 9, "stem": NUMERIC_ITEM["stem"]}],
            "blocks": [{"id": 1, "title": "Heat", "text": "P = VI"}],
            "equations": [{"id": 1, "latex": "P=VI"}],
            "visuals": [],
        },
    }
    state.update(overrides)
    return state


def assert_no_numeric_leak(test: unittest.TestCase, text: str, item: dict[str, Any]) -> None:
    test.assertFalse(hint_leaks_answer(text, item), text)
    spec = item.get("answer_spec") or {}
    if isinstance(spec, str):
        spec = json.loads(spec) if spec.strip() else {}
    for field in spec.get("fields") or spec.get("values") or []:
        for key in ("value", "tolerance"):
            value = field.get(key)
            if value is None:
                continue
            if key == "tolerance" and abs(float(value)) < 1e-12:
                continue
            test.assertNotIn(str(value), text)
            if float(value).is_integer():
                test.assertNotIn(str(int(float(value))), text)


class HintFallbackTest(unittest.TestCase):
    def test_fallback_is_progressive_and_does_not_leak(self) -> None:
        hints = [fallback_hint(NUMERIC_ITEM, level, {}) for level in (1, 2, 3)]
        for hint in hints:
            self.assertTrue(hint.strip())
            assert_no_numeric_leak(self, hint, NUMERIC_ITEM)
        self.assertEqual(len(set(hints)), 3)
        self.assertIn("R = V/I", hints[1])
        self.assertIn("P = VI", hints[2])

    def test_fallback_for_all_seed_items_is_safe(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "ch23.sqlite"
        seed_ch23(db)
        store = open_store(db)
        self.addCleanup(store.close)
        rows = store.conn.execute(
            "SELECT iv.* FROM item_version iv "
            "WHERE iv.status=4 AND iv.is_current=1 ORDER BY iv.id"
        ).fetchall()
        self.assertEqual(len(rows), 22)
        for row in rows:
            item = dict(row)
            for level in (1, 2, 3):
                hint = fallback_hint(item, level, {})
                self.assertTrue(hint.strip(), f"item={item['id']} level={level}")
                self.assertFalse(
                    hint_leaks_answer(hint, item),
                    f"item={item['id']} level={level}: {hint}",
                )
                if int(item.get("answer_type", 3)) == 0:
                    assert_no_numeric_leak(self, hint, item)
            self.assertNotIn("value", public_fields_from_spec(item))
            self.assertNotIn("tolerance", public_fields_from_spec(item))

    def test_leak_guard_catches_formatted_numeric_values(self) -> None:
        for bad in (
            "答案是 4 Ω",
            "答案 4.0 Ω",
            "36 W",
            "8 640 J",
            "8640 J",
            "容差 0.05",
        ):
            self.assertTrue(hint_leaks_answer(bad, NUMERIC_ITEM), bad)
        self.assertFalse(hint_leaks_answer("先写出 R = V/I，再代入已知量。", NUMERIC_ITEM))


class FakeHintTeacher:
    def __init__(self, *, text: str = "先写出 R = V/I，再代入已知量。", fail: bool = False) -> None:
        self.text = text
        self.fail = fail
        self.calls: list[tuple[int, dict[str, Any]]] = []

    def hint(
        self,
        item: dict[str, Any],
        kp: dict[str, Any],
        material: dict[str, Any],
        state: dict[str, Any],
        hint_level: int,
    ) -> str:
        self.calls.append((hint_level, {"item": item, "kp": kp, "material": material, "state": state}))
        if self.fail:
            raise RuntimeError("llm timeout")
        return self.text


class HintPracticeTest(unittest.TestCase):
    def test_hint_level_progresses_without_submission(self) -> None:
        repos = make_practice_repos()
        state = make_practice_state()
        seen: list[str] = []
        for level in (1, 2, 3):
            cmd = practice(
                state,  # type: ignore[arg-type]
                repos=repos,
                ctx=make_ctx(),
                event={"type": "hint"},
            )
            self.assertEqual(cmd.goto, "practice")
            self.assertEqual(cmd.update["hint_level"], level)
            self.assertIsNone(cmd.update["submission"])
            hint = str(cmd.update["hint_text"])
            self.assertTrue(hint.strip())
            assert_no_numeric_leak(self, hint, NUMERIC_ITEM)
            seen.append(hint)
            state = make_practice_state(
                current_item_version_id=9,
                hint_level=cmd.update["hint_level"],
                hint_text=hint,
            )
        self.assertEqual(len(set(seen)), 3)

    def test_teacher_hint_is_used_with_context(self) -> None:
        teacher = FakeHintTeacher(text="先看欧姆定律 R = V/I，再求功率。")
        cmd = practice(
            make_practice_state(current_item_version_id=9),  # type: ignore[arg-type]
            repos=make_practice_repos(),
            ctx=make_ctx(),
            event={"type": "hint"},
            teacher=teacher,  # type: ignore[arg-type]
        )
        self.assertEqual(cmd.update["hint_text"], "先看欧姆定律 R = V/I，再求功率。")
        self.assertEqual(teacher.calls[0][0], 1)
        seen = teacher.calls[0][1]
        self.assertEqual(seen["kp"]["title"], "Heat")
        self.assertEqual(seen["material"]["subject"]["code"], "physics")
        self.assertEqual(seen["state"]["trace_id"], "trace-hint")

    def test_teacher_failure_falls_back(self) -> None:
        cmd = practice(
            make_practice_state(),  # type: ignore[arg-type]
            repos=make_practice_repos(),
            ctx=make_ctx(),
            event={"type": "hint"},
            teacher=FakeHintTeacher(fail=True),  # type: ignore[arg-type]
        )
        hint = str(cmd.update["hint_text"])
        self.assertTrue(hint.strip())
        assert_no_numeric_leak(self, hint, NUMERIC_ITEM)

    def test_teacher_leak_or_empty_falls_back(self) -> None:
        for text in ("答案是 R = 4.0 Ω，P = 36 W，容差 0.05。", "   "):
            cmd = practice(
                make_practice_state(),  # type: ignore[arg-type]
                repos=make_practice_repos(),
                ctx=make_ctx(),
                event={"type": "hint"},
                teacher=FakeHintTeacher(text=text),  # type: ignore[arg-type]
            )
            hint = str(cmd.update["hint_text"])
            self.assertTrue(hint.strip())
            assert_no_numeric_leak(self, hint, NUMERIC_ITEM)


class FakeProvider:
    provider_name = "fake"
    model = "fake-model"

    def __init__(self, text: str) -> None:
        self.text = text
        self.complete_calls: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.complete_calls.append(request)
        return LLMResponse(text=self.text, model=self.model)

    def stream(self, request: LLMRequest) -> Iterator[str]:
        yield self.text


class HintLLMTest(unittest.TestCase):
    def test_load_hint_prompts(self) -> None:
        prompts = load_hint_prompts("physics")
        self.assertIn("hint_level", prompts["hint"])
        self.assertIn("禁止出现", prompts["hint"])
        self.assertIn("Physics", prompts["teacher"])
        self.assertIn("不提前", prompts["system"])

    def test_llm_teacher_hint_payload_omits_answer_values(self) -> None:
        provider = FakeProvider(text="先回忆功率公式，再逐步代入。")
        teacher = LLMTeacher(LLMGateway(provider, retry_delay_s=0), hint_max_tokens=321)
        text = teacher.hint(
            NUMERIC_ITEM,
            {"id": 1, "title": "Heat"},
            {
                "subject": {"code": "physics"},
                "kp": {"id": 1, "title": "Heat"},
                "blocks": [{"title": "Power", "text": "P = VI"}],
                "equations": [],
            },
            {"trace_id": "trace-hint", "memory_pack": {"entries": []}},
            2,
        )
        self.assertEqual(text, "先回忆功率公式，再逐步代入。")
        request = provider.complete_calls[0]
        system = request.messages[0]["content"]
        self.assertIn("hint_level", system)
        self.assertIn("Physics", system)
        payload = json.loads(request.messages[1]["content"])
        self.assertEqual(payload["hint_level"], 2)
        self.assertEqual(payload["item"]["fields"][0]["label"], "Resistance")
        for field in payload["item"]["fields"]:
            self.assertNotIn("value", field)
            self.assertNotIn("tolerance", field)
        serialized_fields = json.dumps(payload["item"]["fields"], ensure_ascii=False)
        self.assertNotIn("4.0", serialized_fields)
        self.assertNotIn("0.05", serialized_fields)
        self.assertEqual(request.max_tokens, 321)
        self.assertEqual(request.metadata.get("purpose"), "hint")
        self.assertEqual(request.metadata.get("trace_id"), "trace-hint")
        self.assertEqual(request.metadata.get("hint_level"), 2)


class GraphFakeTeacher:
    def __init__(self, *, hint_fail: bool = False) -> None:
        self.hint_fail = hint_fail
        self.hint_calls: list[int] = []

    def explain(self, kp, material, state, strategy):
        return Explanation(text="explain")

    def explain_stream(self, kp, material, state, strategy, on_chunk):
        on_chunk("explain")
        return Explanation(text="explain")

    def feedback(self, item, submitted, result, *, trace_id=None):
        return "feedback"

    def answer(self, question, kp, material, state):
        return "answer"

    def answer_stream(self, question, kp, material, state, on_chunk):
        on_chunk("answer")
        return "answer"

    def hint(self, item, kp, material, state, hint_level):
        self.hint_calls.append(hint_level)
        if self.hint_fail:
            raise RuntimeError("llm timeout")
        return f"这是第 {hint_level} 级提示：先写出相关关系式，再逐步代入。"


class GraphFakePlanner:
    def plan_segments(self, kp, material, state, strategy):
        blocks = material.get("blocks") or []
        groups = [blocks[i : i + 3] for i in range(0, len(blocks), 3)]
        return [
            {
                "segment_id": f"seg:{index}",
                "title": f"segment {index}",
                "block_ids": [int(block["id"]) for block in group],
                "goal": "cover blocks",
            }
            for index, group in enumerate(groups[:4])
        ]


class GraphFakeGrader:
    def __call__(self, item, submitted, *, trace_id=None):
        return GradeResult(verdict=1, score=1.0, detail="ok")


class HintGraphTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "ch23.sqlite"
        seed_ch23(self.db)
        self.store = open_store(self.db)
        self.repos = self.store.repos

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _make_graph(self, teacher: GraphFakeTeacher) -> tuple[Any, dict[str, Any]]:
        session_id = self.repos.sessions.create(
            tenant_id=1,
            student_id=2,
            product_id=1,
            chapter_id=1,
            time_budget_s=2400,
            credits_charged=1,
            started_at=1_000_000,
            ends_at=3_400_000,
        )
        ctx = RunContext(
            trace_id="trace-hint-graph",
            thread_id=f"2:1:{session_id}",
            lesson_session_id=session_id,
            kp_id=None,
            step="graph",
            purpose="hint_graph_test",
        )
        graph = build_graph(
            GraphDeps(
                repos=self.repos,
                ctx=ctx,
                teacher=teacher,  # type: ignore[arg-type]
                grader=GraphFakeGrader(),
                planner=GraphFakePlanner(),  # type: ignore[arg-type]
                now_fn=lambda: 1_000_000,
                checkpointer=InMemorySaver(),
            )
        )
        return graph, {"configurable": {"thread_id": ctx.thread_id}}

    def _reach_practice(self, graph: Any, config: dict[str, Any]) -> dict[str, Any]:
        out = graph.invoke(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1}, config=config
        )
        for _ in range(100):
            if not out.get("__interrupt__"):
                self.fail("流程在到达 practice 前结束")
            payload = out["__interrupt__"][0].value
            kind = payload.get("type") if isinstance(payload, dict) else None
            if kind == "practice_question":
                return payload
            if kind == "example_question":
                event = {"type": "skip"}
            else:
                event = {"type": "continue"}
            out = graph.invoke(Command(resume=event), config=config)
        self.fail("超过最大步数未到达 practice")

    def _state_snapshot(self) -> tuple[list[dict[str, Any]], int]:
        rows = self.store.conn.execute(
            "SELECT kp_id, status, correct_n, wrong_n, evidence_n, level "
            "FROM kp_progress WHERE student_id=2 ORDER BY kp_id"
        ).fetchall()
        answers = self.store.conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0]
        return [dict(row) for row in rows], int(answers)

    def test_hint_interrupt_returns_text_without_submission_or_mastery(self) -> None:
        teacher = GraphFakeTeacher()
        graph, config = self._make_graph(teacher)
        first_payload = self._reach_practice(graph, config)
        self.assertEqual(first_payload["hint_level"], 0)
        self.assertIsNone(first_payload["hint"])
        item_id = int(first_payload["q_id"])
        item = self.repos.items.by_version_id(item_id)
        self.assertIsNotNone(item)
        before_progress, before_answers = self._state_snapshot()

        out = graph.invoke(Command(resume={"type": "hint"}), config=config)
        payload1 = out["__interrupt__"][0].value
        self.assertEqual(payload1["type"], "practice_question")
        self.assertEqual(payload1["q_id"], item_id)
        self.assertEqual(payload1["hint_level"], 1)
        self.assertEqual(payload1["hint"], "这是第 1 级提示：先写出相关关系式，再逐步代入。")
        self.assertEqual(teacher.hint_calls, [1])
        self.assertFalse(hint_leaks_answer(payload1["hint"], item))  # type: ignore[arg-type]
        # payload fields 仍不带 value/tolerance。
        for field in payload1.get("fields") or []:
            self.assertNotIn("value", field)
            self.assertNotIn("tolerance", field)
        self.assertEqual(self._state_snapshot(), (before_progress, 0))
        self.assertEqual(before_answers, 0)

        out = graph.invoke(Command(resume={"type": "hint"}), config=config)
        payload2 = out["__interrupt__"][0].value
        self.assertEqual(payload2["hint_level"], 2)
        self.assertNotEqual(payload2["hint"], payload1["hint"])
        self.assertTrue(str(payload2["hint"]).strip())
        # 每次 hint 事件只调用一次 Teacher.hint（payload 重建/重入不重复调用）。
        self.assertEqual(teacher.hint_calls, [1, 2])
        self.assertEqual(self._state_snapshot(), (before_progress, 0))

        events = self.store.conn.execute(
            "SELECT name, props FROM event WHERE name=? ORDER BY id",
            (int(EventName.HINT_USED),),
        ).fetchall()
        self.assertEqual(len(events), 2)
        self.assertEqual(json.loads(events[0]["props"])["hint_level"], 1)
        self.assertEqual(json.loads(events[1]["props"])["hint_level"], 2)

    def test_hint_graph_falls_back_when_teacher_raises(self) -> None:
        teacher = GraphFakeTeacher(hint_fail=True)
        graph, config = self._make_graph(teacher)
        first_payload = self._reach_practice(graph, config)
        item = self.repos.items.by_version_id(int(first_payload["q_id"]))
        self.assertIsNotNone(item)

        out = graph.invoke(Command(resume={"type": "hint"}), config=config)
        payload = out["__interrupt__"][0].value
        self.assertEqual(payload["type"], "practice_question")
        self.assertEqual(payload["hint_level"], 1)
        self.assertTrue(str(payload["hint"]).strip())
        self.assertFalse(hint_leaks_answer(payload["hint"], item))  # type: ignore[arg-type]
        self.assertEqual(teacher.hint_calls, [1])


if __name__ == "__main__":
    unittest.main()
