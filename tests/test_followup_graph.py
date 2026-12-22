"""图级追问回归：5 个 question 入口后回到原阶段/闸门，且不改库、不换题。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.seed import seed_ch23
from domain.enums import (
    LessonEndReason,
    LessonStatus,
    MemoryKind,
    MemorySource,
    MemoryStatus,
    Verdict,
)
from infra.sqlite import open_store
from runtime.teaching.contracts import Explanation, GradeResult, RunContext
from runtime.teaching.graph import GraphDeps, build_graph


class FakeTeacher:
    def __init__(self, *, on_answer: Callable[[], None] | None = None) -> None:
        self.on_answer = on_answer
        self.answer_calls: list[dict[str, Any]] = []
        self.explain_materials: list[dict[str, Any]] = []
        self.hint_calls: list[int] = []

    def explain(self, kp, material, state, strategy):
        return Explanation(text="explain")

    def explain_stream(self, kp, material, state, strategy, on_chunk):
        self.explain_materials.append(material)
        on_chunk("explain")
        return Explanation(text="explain")

    def feedback(self, item, submitted, result, *, trace_id=None):
        return "feedback"

    def answer(self, question, kp, material, state):
        return self.answer_stream(question, kp, material, state, lambda _: None)

    def answer_stream(self, question, kp, material, state, on_chunk):
        self.answer_calls.append(
            {
                "question": question,
                "last_node": state.get("last_node"),
                "before_answer": state.get("last_node") not in ("grade", "review_feedback"),
                "current_item": state.get("current_item"),
                "current_segment": state.get("current_segment"),
            }
        )
        if self.on_answer is not None:
            self.on_answer()
        on_chunk("followup answer")
        return "followup answer"

    def hint(self, item, kp, material, state, hint_level):
        self.hint_calls.append(int(hint_level))
        return "提示：先写出关系式，再逐步代入。"


class FakePlanner:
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


class FakeGrader:
    def __init__(self) -> None:
        self.calls: list[int] = []

    def __call__(self, item, submitted, *, trace_id=None):
        self.calls.append(int(item["item_version_id"]))
        return GradeResult(verdict=int(Verdict.CORRECT), score=1.0, detail="ok")


class FollowupGraphTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "ch23.sqlite"
        seed_ch23(self.db)
        self.store = open_store(self.db)
        self.repos = self.store.repos
        self.start_ms = 2_000_000_000_000
        self.ends_ms = self.start_ms + 2_400_000
        self.now_box = [self.start_ms + 1_000]

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def _make_graph(
        self,
        *,
        teacher: FakeTeacher,
        weak_kp_ids: list[int] | None = None,
    ) -> tuple[Any, dict[str, Any], int]:
        if weak_kp_ids is not None:
            self.repos.memory.upsert(
                tenant_id=1,
                student_id=2,
                chapter_id=1,
                kp_id=None,
                kind=int(MemoryKind.LESSON_SUMMARY),
                memory_key="lesson_summary:prev",
                content="prev summary",
                structured=json.dumps({"weak_kp_ids": weak_kp_ids}),
                confidence=1.0,
                evidence_count=1,
                source=int(MemorySource.OBSERVED),
                status=int(MemoryStatus.CONFIRMED),
                last_seen_at=self.now_box[0] - 1_000,
            )
        session_id = self.repos.sessions.create(
            tenant_id=1,
            student_id=2,
            product_id=1,
            chapter_id=1,
            time_budget_s=2400,
            credits_charged=1,
            started_at=self.start_ms,
            ends_at=self.ends_ms,
        )
        ctx = RunContext(
            trace_id="trace-followup-graph",
            thread_id=f"2:1:{session_id}",
            lesson_session_id=session_id,
            kp_id=None,
            step="graph",
            purpose="followup_graph_test",
        )
        graph = build_graph(
            GraphDeps(
                repos=self.repos,
                ctx=ctx,
                teacher=teacher,  # type: ignore[arg-type]
                grader=FakeGrader(),
                planner=FakePlanner(),  # type: ignore[arg-type]
                now_fn=lambda: self.now_box[0],
                checkpointer=InMemorySaver(),
            )
        )
        config = {"configurable": {"thread_id": ctx.thread_id}}
        return graph, config, session_id

    def _invoke_initial(self, graph: Any, config: dict[str, Any]) -> dict[str, Any]:
        return graph.invoke(
            {"tenant_id": 1, "student_id": 2, "chapter_id": 1}, config=config
        )

    def _payload(self, out: dict[str, Any]) -> dict[str, Any]:
        interrupts = out.get("__interrupt__") or []
        self.assertTrue(interrupts, f"期望 interrupt，实际 out={out.keys()}")
        payload = interrupts[0].value
        self.assertIsInstance(payload, dict)
        return payload

    def _reach_interrupt(
        self,
        graph: Any,
        config: dict[str, Any],
        target_type: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        out = self._invoke_initial(graph, config)
        for _ in range(100):
            payload = self._payload(out)
            kind = payload.get("type")
            if kind == target_type:
                return out, payload
            if kind == "example_question":
                event: dict[str, Any] = {"type": "skip"}
            else:
                event = {"type": "continue"}
            out = graph.invoke(Command(resume=event), config=config)
        self.fail(f"超过最大步数未到达 {target_type}")

    def _snapshot(self) -> tuple[list[dict[str, Any]], int, list[dict[str, Any]]]:
        progress = self.store.conn.execute(
            "SELECT kp_id, status, correct_n, wrong_n, evidence_n, level "
            "FROM kp_progress WHERE student_id=2 ORDER BY kp_id"
        ).fetchall()
        answers = self.store.conn.execute("SELECT COUNT(*) FROM answer").fetchone()[0]
        answer_rows = self.store.conn.execute(
            "SELECT item_version_id, verdict, score, attempt_no, source "
            "FROM answer ORDER BY id"
        ).fetchall()
        return (
            [dict(row) for row in progress],
            int(answers),
            [dict(row) for row in answer_rows],
        )

    def _assert_followup_message(self, out: dict[str, Any]) -> None:
        messages = [
            message
            for message in out.get("messages", [])
            if ((getattr(message, "response_metadata", None) or {}).get("meta") or {})
            .get("kind")
            == "followup"
        ]
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].content, "followup answer")

    def test_review_question_returns_to_review_same_item(self) -> None:
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(teacher=teacher, weak_kp_ids=[2])
        _, first = self._reach_interrupt(graph, config, "review_question")
        q_id = int(first["q_id"])
        state_before = graph.get_state(config).values
        self.assertEqual(state_before["review_index"], 0)
        snapshot_before = self._snapshot()

        out = graph.invoke(
            Command(resume={"type": "question", "text": "为什么要除以 2?"}),
            config=config,
        )
        payload = self._payload(out)
        self.assertEqual(payload["type"], "review_question")
        self.assertEqual(payload, first)

        state = graph.get_state(config).values
        self.assertEqual(state["review_index"], 0)
        self.assertFalse(state["review_done"])
        self.assertEqual(state["last_node"], "review")
        self.assertIsNone(state["pending_question"])
        self.assertEqual(int(state["current_item_version_id"]), q_id)
        self.assertIsNone(state.get("last_verdict"))
        self._assert_followup_message(out)
        self.assertEqual(self._snapshot(), snapshot_before)
        self.assertEqual(len(teacher.answer_calls), 1)
        self.assertEqual(teacher.answer_calls[0]["last_node"], "review")
        self.assertTrue(teacher.answer_calls[0]["before_answer"])
        self.assertEqual(
            int(teacher.answer_calls[0]["current_item"]["item_version_id"]), q_id
        )

    def test_explain_kp_question_returns_to_student_turn(self) -> None:
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(teacher=teacher)
        _, first = self._reach_interrupt(graph, config, "student_turn")
        self.assertEqual(first["last_node"], "explain_kp")
        state_before = graph.get_state(config).values
        snapshot_before = self._snapshot()

        out = graph.invoke(
            Command(resume={"type": "question", "text": "这里的定义是什么?"}),
            config=config,
        )
        payload = self._payload(out)
        self.assertEqual(payload["type"], "student_turn")
        self.assertEqual(payload, first)

        state = graph.get_state(config).values
        self.assertEqual(state["last_node"], "explain_kp")
        self.assertEqual(
            state["explain_index"], state_before["explain_index"]
        )
        self.assertIsNone(state["pending_question"])
        self._assert_followup_message(out)
        self.assertEqual(self._snapshot(), snapshot_before)
        self.assertEqual(len(teacher.answer_calls), 1)
        self.assertEqual(teacher.answer_calls[0]["last_node"], "explain_kp")
        self.assertTrue(teacher.answer_calls[0]["before_answer"])

    def test_explain_skip_goes_to_worked_example_then_practice_without_extra_explain(self) -> None:
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(teacher=teacher)
        _, first = self._reach_interrupt(graph, config, "student_turn")
        self.assertEqual(first["last_node"], "explain_kp")
        state_before = graph.get_state(config).values
        segment_count = len(state_before["explain_segments"])
        self.assertGreater(segment_count, 1)
        self.assertEqual(len(teacher.explain_materials), 1)
        snapshot_before = self._snapshot()

        # explain skip → worked_example interrupt，跳过剩余讲解，不新增讲解流或证据
        out = graph.invoke(Command(resume={"type": "skip"}), config=config)
        payload = self._payload(out)
        self.assertEqual(payload["type"], "example_question")
        state = graph.get_state(config).values
        self.assertTrue(state["explain_done"])
        self.assertEqual(state["explain_index"], segment_count)
        self.assertIsNone(state["pending_question"])
        self.assertEqual(state["last_node"], "explain_kp")
        self.assertEqual(len(teacher.explain_materials), 1)
        self.assertEqual(self._snapshot(), snapshot_before)

        # 跳过例题 → practice；仍不再进入 explain
        out = graph.invoke(Command(resume={"type": "skip"}), config=config)
        payload = self._payload(out)
        self.assertEqual(payload["type"], "practice_question")
        state = graph.get_state(config).values
        self.assertTrue(state["explain_done"])
        self.assertEqual(state["explain_index"], segment_count)
        self.assertEqual(len(teacher.explain_materials), 1)
        self.assertEqual(self._snapshot(), snapshot_before)
        q_id = int(payload["q_id"])

        # 跳过后练习追问仍回同一题、保留 state/证据不变
        out = graph.invoke(
            Command(resume={"type": "question", "text": "第一步怎么开始?"}),
            config=config,
        )
        payload = self._payload(out)
        self.assertEqual(payload["type"], "practice_question")
        self.assertEqual(int(payload["q_id"]), q_id)
        state = graph.get_state(config).values
        self.assertEqual(state["last_node"], "practice")
        self.assertIsNone(state["pending_question"])
        self.assertEqual(self._snapshot(), snapshot_before)
        self.assertEqual(teacher.answer_calls[-1]["last_node"], "practice")
        self.assertTrue(teacher.answer_calls[-1]["before_answer"])

    def test_worked_example_question_returns_to_same_example(self) -> None:
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(teacher=teacher)
        _, first = self._reach_interrupt(graph, config, "example_question")
        q_id = int(first["q_id"])
        snapshot_before = self._snapshot()

        out = graph.invoke(
            Command(resume={"type": "question", "text": "这一步怎么来的?"}),
            config=config,
        )
        payload = self._payload(out)
        self.assertEqual(payload["type"], "example_question")
        self.assertEqual(payload, first)
        self.assertEqual(int(payload["q_id"]), q_id)

        state = graph.get_state(config).values
        self.assertEqual(state["last_node"], "worked_example")
        self.assertIsNone(state["pending_question"])
        self.assertIsNone(state.get("example_result"))
        self.assertEqual(int(state["current_item_version_id"]), q_id)
        self.assertIsNone(state.get("last_verdict"))
        self._assert_followup_message(out)
        self.assertEqual(self._snapshot(), snapshot_before)
        self.assertEqual(len(teacher.answer_calls), 1)
        self.assertEqual(teacher.answer_calls[0]["last_node"], "worked_example")
        self.assertTrue(teacher.answer_calls[0]["before_answer"])

    def test_practice_question_returns_to_same_item_with_hint_preserved(self) -> None:
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(teacher=teacher)
        _, first = self._reach_interrupt(graph, config, "practice_question")
        q_id = int(first["q_id"])
        self.assertEqual(first["hint_level"], 0)
        self.assertIsNone(first["hint"])

        # 先点一次提示，再追问；回到 practice 后提示等级/文本应保留且不重复调 LLM。
        out = graph.invoke(Command(resume={"type": "hint"}), config=config)
        after_hint = self._payload(out)
        self.assertEqual(after_hint["type"], "practice_question")
        self.assertEqual(after_hint["hint_level"], 1)
        self.assertTrue(str(after_hint["hint"]).strip())
        self.assertEqual(teacher.hint_calls, [1])
        snapshot_before = self._snapshot()

        out = graph.invoke(
            Command(resume={"type": "question", "text": "为什么先算电阻?"}),
            config=config,
        )
        payload = self._payload(out)
        self.assertEqual(payload["type"], "practice_question")
        self.assertEqual(payload, after_hint)
        self.assertEqual(int(payload["q_id"]), q_id)
        self.assertEqual(payload["hint_level"], 1)
        self.assertEqual(payload["hint"], after_hint["hint"])

        state = graph.get_state(config).values
        self.assertEqual(state["last_node"], "practice")
        self.assertIsNone(state["pending_question"])
        self.assertEqual(int(state["current_item_version_id"]), q_id)
        self.assertEqual(int(state["answer_attempt"]), 1)
        self.assertEqual(int(state["hint_level"]), 1)
        self.assertEqual(state["hint_text"], after_hint["hint"])
        self.assertIsNone(state.get("last_verdict"))
        self._assert_followup_message(out)
        self.assertEqual(self._snapshot(), snapshot_before)
        self.assertEqual(teacher.hint_calls, [1])
        self.assertEqual(len(teacher.answer_calls), 1)
        self.assertEqual(teacher.answer_calls[0]["last_node"], "practice")
        self.assertTrue(teacher.answer_calls[0]["before_answer"])
        self.assertEqual(
            int(teacher.answer_calls[0]["current_item"]["item_version_id"]), q_id
        )

    def test_grade_feedback_question_returns_to_student_turn_unchanged(self) -> None:
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(teacher=teacher)
        _, practice_payload = self._reach_interrupt(graph, config, "practice_question")
        q_id = int(practice_payload["q_id"])

        out = graph.invoke(
            Command(resume={"type": "submit", "answer": "fake answer"}),
            config=config,
        )
        first = self._payload(out)
        self.assertEqual(first["type"], "student_turn")
        self.assertEqual(first["last_node"], "grade")
        self.assertIn("retry", first["options"])
        state_before = graph.get_state(config).values
        verdict_before = state_before.get("last_verdict")
        self.assertIsNotNone(verdict_before)
        snapshot_before = self._snapshot()
        self.assertEqual(snapshot_before[1], 1)

        out = graph.invoke(
            Command(resume={"type": "question", "text": "为什么这道题算错了?"}),
            config=config,
        )
        payload = self._payload(out)
        self.assertEqual(payload["type"], "student_turn")
        self.assertEqual(payload, first)

        state = graph.get_state(config).values
        self.assertEqual(state["last_node"], "grade")
        self.assertEqual(state.get("last_verdict"), verdict_before)
        self.assertIsNone(state["pending_question"])
        self.assertEqual(int(state["current_item_version_id"]), q_id)
        self._assert_followup_message(out)
        self.assertEqual(self._snapshot(), snapshot_before)
        self.assertEqual(len(teacher.answer_calls), 1)
        self.assertEqual(teacher.answer_calls[0]["last_node"], "grade")
        self.assertFalse(teacher.answer_calls[0]["before_answer"])

    def test_timebox_guard_applies_on_followup_reentry(self) -> None:
        teacher = FakeTeacher(
            on_answer=lambda: self.now_box.__setitem__(0, self.ends_ms + 1)
        )
        graph, config, session_id = self._make_graph(
            teacher=teacher, weak_kp_ids=[2]
        )
        _, first = self._reach_interrupt(graph, config, "review_question")
        self.assertEqual(first["type"], "review_question")

        out = graph.invoke(
            Command(resume={"type": "question", "text": "why?"}), config=config
        )
        self.assertFalse(out.get("__interrupt__"))
        session = self.repos.sessions.get(session_id)
        self.assertEqual(session["status"], int(LessonStatus.ENDED))
        self.assertEqual(session["ended_reason"], int(LessonEndReason.TIMEOUT))
        self.assertEqual(self._snapshot()[1], 0)

    def test_review_submit_pauses_for_feedback_then_continue_advances(self) -> None:
        teacher = FakeTeacher()
        graph, config, session_id = self._make_graph(
            teacher=teacher, weak_kp_ids=[2, 4]
        )
        _, first = self._reach_interrupt(graph, config, "review_question")
        self.assertEqual(first["index"], 0)
        self.assertEqual(first["total"], 2)
        first_q_id = int(first["q_id"])
        snapshot_before = self._snapshot()

        out = graph.invoke(
            Command(resume={"type": "submit", "answer": "fake answer"}),
            config=config,
        )
        payload = self._payload(out)
        self.assertEqual(
            payload,
            {
                "type": "student_turn",
                "last_node": "review_feedback",
                "options": ["continue", "question"],
            },
        )
        self.assertNotIn("retry", payload["options"])
        state = graph.get_state(config).values
        self.assertEqual(state["last_node"], "review_feedback")
        self.assertEqual(state["review_index"], 1)
        self.assertFalse(state["review_done"])
        self.assertIsNone(state["pending_question"])
        result = state["review_result"]
        self.assertEqual(result["item_version_id"], first_q_id)
        self.assertEqual(result["verdict"], int(Verdict.CORRECT))
        self.assertEqual(result["index"], 0)
        self.assertEqual(result["total"], 2)
        self.assertTrue(result["has_more"])
        self.assertEqual(result["feedback"], "ok")
        self.assertEqual(state["last_feedback"], "ok")
        self.assertEqual(
            [row["source"] for row in self._snapshot()[2]],
            [2],
        )
        progress_after_first = self._snapshot()[0]
        self.assertEqual(progress_after_first, snapshot_before[0])

        out = graph.invoke(Command(resume={"type": "continue"}), config=config)
        second = self._payload(out)
        self.assertEqual(second["type"], "review_question")
        self.assertEqual(second["index"], 1)
        self.assertEqual(second["total"], 2)
        self.assertNotEqual(int(second["q_id"]), first_q_id)
        second_q_id = int(second["q_id"])
        state = graph.get_state(config).values
        self.assertEqual(state["review_index"], 1)
        self.assertIsNone(state["review_result"])
        self.assertEqual(int(state["current_item_version_id"]), second_q_id)

        out = graph.invoke(
            Command(resume={"type": "submit", "answer": "fake answer"}),
            config=config,
        )
        payload = self._payload(out)
        self.assertEqual(payload["type"], "student_turn")
        self.assertEqual(payload["last_node"], "review_feedback")
        self.assertEqual(payload["options"], ["continue", "question"])
        state = graph.get_state(config).values
        self.assertTrue(state["review_done"])
        self.assertEqual(state["review_index"], 2)
        self.assertFalse(state["review_result"]["has_more"])
        self.assertEqual(state["review_result"]["index"], 1)
        self.assertEqual(state["review_result"]["item_version_id"], second_q_id)
        rows = self._snapshot()[2]
        self.assertEqual([row["source"] for row in rows], [2, 2])
        self.assertEqual([row["attempt_no"] for row in rows], [1, 1])
        self.assertEqual(self._snapshot()[0], snapshot_before[0])

        # 最后一题 feedback continue → review_end → join explain_kp → 同 turn 讲解。
        out = graph.invoke(Command(resume={"type": "continue"}), config=config)
        payload = self._payload(out)
        self.assertEqual(payload["type"], "student_turn")
        self.assertEqual(payload["last_node"], "explain_kp")
        self.assertTrue(teacher.explain_materials)
        self.assertEqual(self._snapshot()[0], snapshot_before[0])
        self.assertEqual(len(self._snapshot()[2]), 2)
        session = self.repos.sessions.get(session_id)
        self.assertEqual(session["status"], int(LessonStatus.ACTIVE))

    def test_review_feedback_completion_clears_item_for_explain_followup(self) -> None:
        """最后一题反馈 continue 后清 current_item_version_id，explain 追问不注入旧复习题。"""
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(teacher=teacher, weak_kp_ids=[2])
        _, first = self._reach_interrupt(graph, config, "review_question")
        total = int(first["total"])
        self.assertGreaterEqual(total, 1)
        out: dict[str, Any] = {}
        for index in range(total):
            out = graph.invoke(
                Command(resume={"type": "submit", "answer": "fake answer"}),
                config=config,
            )
            self.assertEqual(
                self._payload(out)["last_node"], "review_feedback"
            )
            out = graph.invoke(
                Command(resume={"type": "continue"}), config=config
            )
            if index < total - 1:
                self.assertEqual(
                    self._payload(out)["type"], "review_question"
                )
        payload = self._payload(out)
        self.assertEqual(payload["type"], "student_turn")
        self.assertEqual(payload["last_node"], "explain_kp")
        state = graph.get_state(config).values
        self.assertIsNone(state["current_item_version_id"])

        # explain 阶段追问：老师收到的 state 不应带旧 review item。
        out = graph.invoke(
            Command(resume={"type": "question", "text": "为什么?"}),
            config=config,
        )
        self._assert_followup_message(out)
        self.assertEqual(len(teacher.answer_calls), 1)
        self.assertEqual(teacher.answer_calls[0]["last_node"], "explain_kp")
        self.assertIsNone(teacher.answer_calls[0]["current_item"])

    def test_review_feedback_question_uses_after_feedback_and_returns_to_gate(self) -> None:
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(
            teacher=teacher, weak_kp_ids=[2, 4]
        )
        _, first = self._reach_interrupt(graph, config, "review_question")
        q_id = int(first["q_id"])
        out = graph.invoke(
            Command(resume={"type": "submit", "answer": "fake answer"}),
            config=config,
        )
        feedback_payload = self._payload(out)
        self.assertEqual(feedback_payload["last_node"], "review_feedback")
        snapshot_after_submit = self._snapshot()
        result_before = graph.get_state(config).values["review_result"]

        out = graph.invoke(
            Command(resume={"type": "question", "text": "为什么这题这样算?"}),
            config=config,
        )
        payload = self._payload(out)
        self.assertEqual(payload, feedback_payload)
        state = graph.get_state(config).values
        self.assertEqual(state["last_node"], "review_feedback")
        self.assertEqual(state["review_result"], result_before)
        self.assertIsNone(state["pending_question"])
        self.assertEqual(int(state["current_item_version_id"]), q_id)
        self._assert_followup_message(out)
        self.assertEqual(self._snapshot(), snapshot_after_submit)
        self.assertEqual(len(teacher.answer_calls), 1)
        self.assertEqual(teacher.answer_calls[0]["last_node"], "review_feedback")
        self.assertFalse(teacher.answer_calls[0]["before_answer"])
        self.assertEqual(
            int(teacher.answer_calls[0]["current_item"]["item_version_id"]), q_id
        )

        # 追问后 continue 仍正常进入下一题反馈流程。
        out = graph.invoke(Command(resume={"type": "continue"}), config=config)
        second = self._payload(out)
        self.assertEqual(second["type"], "review_question")
        self.assertEqual(second["index"], 1)

    def test_review_continue_before_deadline_reinterrupts_same_question(self) -> None:
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(
            teacher=teacher, weak_kp_ids=[2]
        )
        _, first = self._reach_interrupt(graph, config, "review_question")
        snapshot_before = self._snapshot()

        out = graph.invoke(Command(resume={"type": "continue"}), config=config)
        payload = self._payload(out)
        self.assertEqual(payload["type"], "review_question")
        self.assertEqual(payload, first)
        state = graph.get_state(config).values
        self.assertEqual(state["review_index"], 0)
        self.assertFalse(state["review_done"])
        self.assertEqual(int(state["current_item_version_id"]), int(first["q_id"]))
        self.assertEqual(self._snapshot(), snapshot_before)
        self.assertEqual(teacher.answer_calls, [])

    def test_review_continue_at_deadline_times_out_to_explain(self) -> None:
        teacher = FakeTeacher()
        graph, config, _ = self._make_graph(
            teacher=teacher, weak_kp_ids=[2]
        )
        _, first = self._reach_interrupt(graph, config, "review_question")
        self.now_box[0] = int(first["deadline_ms"])

        out = graph.invoke(Command(resume={"type": "continue"}), config=config)
        payload = self._payload(out)
        self.assertEqual(payload["type"], "student_turn")
        self.assertEqual(payload["last_node"], "explain_kp")
        state = graph.get_state(config).values
        self.assertTrue(state["review_done"])
        # review_timeout 已被 review_end -> explain_kp 消费并清掉；直接用 last_feedback 验证走了超时分支。
        self.assertFalse(state["review_timeout"])
        self.assertEqual(state["review_index"], 0)
        self.assertEqual(
            state["last_feedback"],
            "复习时间到，接下来先回顾薄弱点，再进行本章讲解。",
        )
        self.assertTrue(teacher.explain_materials)
        self.assertEqual(self._snapshot()[1], 0)

    def test_review_deadline_applies_on_followup_reentry(self) -> None:
        deadline_advance = self.now_box[0] + 5 * 60 * 1000 + 1
        teacher = FakeTeacher(
            on_answer=lambda: self.now_box.__setitem__(0, deadline_advance)
        )
        graph, config, session_id = self._make_graph(
            teacher=teacher, weak_kp_ids=[2]
        )
        _, first = self._reach_interrupt(graph, config, "review_question")
        self.assertEqual(first["deadline_ms"], self.now_box[0] + 5 * 60 * 1000)

        out = graph.invoke(
            Command(resume={"type": "question", "text": "why?"}), config=config
        )
        payload = self._payload(out)
        # 复习 5 分钟到点后不再重出 review_question，而是跳过复习进入 explain_kp 后的闸门。
        self.assertEqual(payload["type"], "student_turn")
        self.assertEqual(payload["last_node"], "explain_kp")
        state = graph.get_state(config).values
        self.assertTrue(state["review_done"])
        self.assertEqual(state["review_index"], 0)
        self.assertEqual(
            state["last_feedback"],
            "复习时间到，接下来先回顾薄弱点，再进行本章讲解。",
        )
        self.assertEqual(self._snapshot()[1], 0)
        session = self.repos.sessions.get(session_id)
        self.assertEqual(session["status"], int(LessonStatus.ACTIVE))
        self.assertTrue(teacher.explain_materials)
        weak_ids = [
            item.get("kp_id")
            for item in teacher.explain_materials[-1].get("weak_kps", [])
        ]
        self.assertIn(2, weak_ids)


if __name__ == "__main__":
    unittest.main()
