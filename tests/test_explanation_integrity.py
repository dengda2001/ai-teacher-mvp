"""Offline source recovery and provider completion signals, independent of prose quality."""
import json
import sqlite3
from contextlib import closing
from unittest import skipUnless
from unittest.mock import Mock

from api.dev_components import DevTeacher
from app.course_import import read_course, stage_course
from llm.teacher import LLMTeacher
from llm.types import LLMResponse
from runtime.teaching.explanation import incomplete
from runtime.teaching.nodes import explain_kp, followup_agent
from tests.test_api_bff import ApiTestBase
from tests.test_course_import import BANK, ROOT
from tests.test_explain import make_ctx, make_state


class ExplanationIntegrityTests(ApiTestBase):
    def test_partial_responses_do_not_complete_or_leak_into_a_retry(self):
        gateway = Mock()
        gateway.provider.supports_tools = False
        teacher = LLMTeacher(gateway)
        state = make_state()
        state.update(last_node="explain_kp", pending_question="为什么？")
        for reason in ("stream_error", "length", "content_filter"):
            def stream(request, callback):
                callback("半截答案。")
                return LLMResponse("半截答案。", "offline", finish_reason=reason)

            gateway.stream.side_effect = stream
            out = explain_kp(state, repos=None, ctx=make_ctx(), teacher=teacher)
            self.assertFalse(out["explain_done"])
            reply = followup_agent(state, repos=None, ctx=make_ctx(), teacher=teacher)
            self.assertEqual(reply.goto, "student_turn")
            for message in (out["messages"][0], reply.update["messages"][0]):
                self.assertTrue(message.response_metadata["meta"]["incomplete"])
                self.assertIn("缺少本段教材正文", message.content)
                self.assertNotIn("半截答案", message.content)
        gateway.stream.side_effect = None
        gateway.stream.return_value = LLMResponse("为什么？因为条件成立。", "offline", finish_reason="stop")
        out = explain_kp(state, repos=None, ctx=make_ctx(), teacher=teacher)
        self.assertTrue(out["explain_done"])

    def test_unverified_live_formula_is_replaced_with_the_source(self):
        gateway = Mock()
        gateway.provider.supports_tools = True
        gateway.provider.supports_stream_tools = True
        gateway.stream.return_value = LLMResponse("E = mc^3", "offline", finish_reason="stop")
        teacher = LLMTeacher(gateway)
        state = make_state()
        state["context_pack"]["blocks"] = [{"id": 501, "text": "Current transfers energy."}]
        out = explain_kp(state, repos=None, ctx=make_ctx(), teacher=teacher)
        self.assertFalse(out["explain_done"])
        self.assertIn("Current transfers energy.", out["messages"][0].content)
        self.assertNotIn("mc^3", out["messages"][0].content)
        self.assertEqual(teacher.last_tool_summary["fallback"], "ungrounded")

    def test_closed_question_and_observable_truncation(self):
        for text in ("", "   ", "所以，", "功率 =", "结果是多少？", "请你回答。"):
            self.assertTrue(incomplete(text))
        self.assertFalse(incomplete("结果是多少？可以直接由式子得出。"))

    def test_dev_teacher_missing_source_stays_retryable(self):
        out = explain_kp(make_state(), repos=None, ctx=make_ctx(), teacher=DevTeacher())
        self.assertFalse(out["explain_done"])
        self.assertIn("缺少本段教材正文", out["messages"][0].content)

    def test_missing_material_does_not_expose_assessment_content(self):
        teacher = Mock()
        teacher.answer_stream.side_effect = TimeoutError
        state = make_state()
        state.update(last_node="practice", pending_question="答案是什么？")
        state["context_pack"]["blocks"] = [{"text": "不得展示的整段内容"}]
        result = followup_agent(state, repos=None, ctx=make_ctx(), teacher=teacher)
        self.assertEqual(result.goto, "practice")
        self.assertNotIn("不得展示", result.update["messages"][0].content)

    @skipUnless(BANK.exists(), "requires local review snapshot")
    def test_two_subject_source_recovery(self):
        plan = json.loads((ROOT / "data/pilots/financial-maths.json").read_text())
        bundle = read_course(BANK, plan)
        with closing(sqlite3.connect(self.make_db())) as con:
            con.row_factory = sqlite3.Row
            maths = stage_course(con, bundle)["chapter_id"]
            physics = con.execute("SELECT id FROM chapter WHERE id != ?", (maths,)).fetchone()[0]
            for chapter in (physics, maths):
                block = dict(con.execute(
                    "SELECT b.*, k.title FROM lesson_block b JOIN knowledge_point k "
                    "ON k.id=b.knowledge_point_id WHERE k.chapter_id=? AND k.is_teachable=1 "
                    "AND b.kind=2 ORDER BY length(b.text) DESC LIMIT 1", (chapter,)
                ).fetchone())
                state = make_state()
                state["context_pack"] = {
                    "kp": {"title": block["title"]},
                    "blocks": [dict(block, id=907), {"id": 805, "text": "不属于当前段。"}],
                }
                state["explain_segments"] = [{"segment_id": "changed", "block_ids": [907]}]
                timeout = Mock()
                timeout.explain_stream.side_effect = TimeoutError
                for teacher in (timeout, DevTeacher()):
                    out = explain_kp(state, repos=None, ctx=make_ctx(), teacher=teacher)
                    text = out["messages"][0].content
                    self.assertIn(block["text"].strip(), text)
                    self.assertIn(block["code"], text)
                    self.assertNotIn("不属于当前段", text)
                    if teacher is timeout:
                        self.assertFalse(out["explain_done"])
