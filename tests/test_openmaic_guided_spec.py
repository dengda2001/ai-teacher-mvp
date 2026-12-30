"""MAIC-15C-2D guided-board spec generation and review-store tests."""
from __future__ import annotations

import copy
import json
import os
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app import openmaic_board as board
from app import openmaic_guided_board as guided
from app import openmaic_guided_spec as spec_mod
from scripts import openmaic_guided_spec as cli


def _intro_plan() -> dict:
    content, ids = board.slide_canvas("intro", "Heat and electrical power", "Current transfers energy to a conductor.")
    return {
        "kp_id": "heat", "role": "intro", "title": "Heat and electrical power",
        "scene": {"id": "scene_intro", "stageId": "stage_x", "title": "Heat and electrical power",
                  "order": 1, "type": "slide", "content": content,
                  "actions": [{"type": "speech", "text": "Hello."}]},
        "scene_type": "slide", "anchors": ["/section#heat"], "assets": [],
        "evidence": {"action": {"type": "slide_walkthrough", "targets": list(ids.values())[:2]}},
        "playback_policy": {"effect_auto_clear_ms": 5000},
    }


def _course() -> dict:
    return {
        "course_id": "physics_heat", "title": "Heating effect of an electric current",
        "source": {"path": "sample.html", "sha256": "a" * 64, "revision": "r1"},
        "cues": {}, "plans": [_intro_plan()],
        "teacher_script": {"heat": {
            "status": "generated",
            "question": "Why does a wire heat up?",
            "understand": "Charges collide with the lattice.",
            "takeaway": "Heating comes from collisions with the lattice.",
            "source_refs": [{"scene": "reading", "selector": "#cue1",
                             "quote": "Current transfers energy to a conductor."}],
            "visual_actions": [],
            "speech_units": [
                {"scene": "intro", "index": 0, "text": "Welcome. Let's build the heating formula."},
                {"scene": "reading", "index": 0, "text": "The current transfers energy to the lattice. What is the result?"},
            ],
        }},
    }


GOOD = {
    "schema": "openmaic-guided-board/1",
    "kp_id": "heat",
    "title": "Deriving P = I²R",
    "intro": "Watch each step appear from left to right.",
    "lines": [
        {"id": "heading", "type": "text", "style": "heading", "parts": ["Deriving P = I²R"]},
        {"id": "power", "type": "latex", "parts": ["P", "=", "V", "I"]},
        {"id": "sub", "type": "latex", "parts": ["P", "=", "I^2 R"]},
        {"id": "question", "type": "text", "style": "question", "parts": ["Think first: what happens to P?"]},
        {"id": "options", "type": "text", "style": "options", "parts": ["A) same", "B) four times"]},
    ],
    "steps": [
        {"type": "speech", "text": "Welcome. Let's build the heating formula."},
        {"type": "reveal", "target": "heading"},
        {"type": "reveal", "target": "power"},
        {"type": "speech", "text": "Power is P equals V times I."},
        {"type": "reveal", "target": "sub"},
        {"type": "speech", "text": "Substitute to get P equals I squared R."},
        {"type": "reveal", "target": "question"},
        {"type": "reveal", "target": "options"},
        {"type": "speech", "text": "Pause and think: what happens to the power?"},
    ],
    "source_refs": ["#cue1"],
    "question": {"prompt": "Think first: what happens to P?", "options": ["A) same", "B) four times"]},
}


class GuidedSpecTest(unittest.TestCase):
    def setUp(self):
        self.course = _course()
        self.context = spec_mod.build_context(self.course, "heat")

    def test_context_contains_only_public_teacher_script_and_quotes(self):
        self.assertEqual(self.context["kp"]["target"], "heat")
        self.assertEqual(self.context["kp"]["title"], "Heat and electrical power")
        self.assertIn("Current transfers energy", self.context["kp"]["intro_line"])
        self.assertEqual(self.context["source_quotes"],
                         [{"selector": "#cue1", "text": "Current transfers energy to a conductor."}])
        self.assertEqual(len(self.context["teacher_script"]), 2)
        self.assertEqual(self.context["teacher_script"][0]["scene"], "intro")
        missing = copy.deepcopy(self.course)
        missing["teacher_script"]["heat"]["status"] = "fallback"
        with self.assertRaisesRegex(ValueError, "teacher_script_missing"):
            spec_mod.build_context(missing, "heat")
        with self.assertRaisesRegex(ValueError, "intro_missing"):
            spec_mod.build_context(self.course, "missing")

    def test_validate_candidate_accepts_good_and_rejects_bad(self):
        self.assertEqual(spec_mod.validate_candidate(GOOD, self.context), [])
        bad_cases = [
            (dict(kp_id="other"), "kp_id must match"),
            (dict(source_refs=["#cue9"]), "source_refs"),
            (dict(source_refs=[]), "source_refs"),
            (dict(steps=[{"type": "speech", "text": "No question."}, {"type": "reveal", "target": "heading"}]),
             "steps must contain 5-30"),
            (dict(question={"prompt": "P?", "answer": ["B"]}), "invalid_board_question"),
            (dict(question={"prompt": "P?", "options": []}), "invalid_board_question"),
        ]
        for change, message in bad_cases:
            bad = copy.deepcopy(GOOD) | change
            issues = spec_mod.validate_candidate(bad, self.context)
            self.assertTrue(any(message in issue for issue in issues), (message, issues))
        script = copy.deepcopy(GOOD)
        script["lines"] = script["lines"][:2]
        script["steps"] = [step for step in script["steps"]
                           if step.get("target") not in ("sub", "question", "options")]
        self.assertTrue(any("lines must contain" in issue
                            for issue in spec_mod.validate_candidate(script, self.context)))
        script = copy.deepcopy(GOOD)
        script["steps"][-1] = {"type": "speech", "text": "No question here."}
        self.assertTrue(any("pose a question" in issue
                            for issue in spec_mod.validate_candidate(script, self.context)))
        script = copy.deepcopy(GOOD)
        script["lines"][0]["parts"] = ["<b>x</b>"]
        self.assertTrue(any("markup" in issue for issue in spec_mod.validate_candidate(script, self.context)))
        script = copy.deepcopy(GOOD)
        script["lines"][0]["style"] = "body"
        script["lines"][3]["style"] = "body"
        self.assertTrue(any("style=question" in issue for issue in spec_mod.validate_candidate(script, self.context)))

    def test_generate_cache_retry_fallback_budget_and_config(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)

        class FakeResponse:
            status_code = 200
            def __init__(self, body): self._body = body
            def json(self): return self._body
            def raise_for_status(self): return None

        def body(spec):
            return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(spec)}}],
                    "model": spec_mod.MODEL, "usage": {"prompt_tokens": 800, "completion_tokens": 300}}

        with patch.dict(os.environ, dict(LLM_MODEL=spec_mod.MODEL, LLM_API_KEY="sample-key",
                                         LLM_BASE_URL="https://example.invalid")):
            with patch.object(spec_mod.httpx, "post", return_value=FakeResponse(body(GOOD))) as post:
                first = spec_mod.generate(self.course, "heat", out)
                second = spec_mod.generate(self.course, "heat", out)
            post.assert_called_once()
            self.assertEqual(first["status"], "generated")
            self.assertEqual(second["spec"], GOOD)
            self.assertFalse(any("sample-key" in p.read_text() for p in out.rglob("*.json")))

            bad = copy.deepcopy(GOOD)
            bad["source_refs"] = ["#missing"]
            with patch.object(spec_mod.httpx, "post",
                              side_effect=[FakeResponse(body(bad)), FakeResponse(body(GOOD))]) as post:
                retried = spec_mod.generate(self.course, "heat", out / "retry")
            self.assertEqual(post.call_count, 2)
            self.assertEqual(retried["status"], "generated")
            messages = post.call_args_list[1].kwargs["json"]["messages"]
            self.assertEqual(messages[-2]["role"], "assistant")
            self.assertIn("rejected by the guided-board validator", messages[-1]["content"])
            statuses = sorted(json.loads(p.read_text())["status"]
                              for p in (out / "retry" / "attempts").glob("*.json"))
            self.assertEqual(statuses, ["invalid", "ok"])

            with patch.object(spec_mod.httpx, "post", return_value=FakeResponse(body(bad))) as post:
                failed = spec_mod.generate(self.course, "heat", out / "fail")
            self.assertEqual(failed["status"], "fallback")
            self.assertEqual(post.call_count, spec_mod.ATTEMPTS)

        with patch.dict(os.environ, dict(LLM_MODEL=spec_mod.MODEL, LLM_API_KEY="sample-key",
                                         LLM_BASE_URL="https://example.invalid")), \
                patch.object(spec_mod, "LIMIT", 0), patch.object(spec_mod.httpx, "post") as post:
            blocked = spec_mod.generate(self.course, "heat", out / "budget")
        post.assert_not_called()
        self.assertEqual(blocked, {"status": "fallback", "errors": ["budget_exceeded"]})
        with patch.dict(os.environ, {"LLM_API_KEY": ""}), self.assertRaisesRegex(ValueError, "configuration"):
            spec_mod.generate(self.course, "heat", out / "noconfig")

    def test_store_submit_approve_rollback_and_tamper(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = spec_mod.GuidedBoardStore(Path(tmp.name) / "boards.sqlite")
        v1 = store.submit("physics_heat:heat", GOOD)
        self.assertEqual(store.submit("physics_heat:heat", GOOD), v1)
        self.assertEqual(store.get(v1)["spec"], GOOD)
        self.assertIsNone(store.latest_approved("physics_heat:heat"))
        with self.assertRaisesRegex(ValueError, "reviewer_required"):
            store.approve(v1, " ")
        with self.assertRaisesRegex(ValueError, "unknown_revision"):
            store.approve("nope", "teacher")
        store.approve(v1, "teacher")
        self.assertEqual(store.latest_approved("physics_heat:heat")["revision"], v1)
        changed = copy.deepcopy(GOOD)
        changed["title"] = "Second version"
        v2 = store.submit("physics_heat:heat", changed)
        self.assertNotEqual(v1, v2)
        store.approve(v2, "teacher")
        self.assertEqual(store.latest_approved("physics_heat:heat")["revision"], v2)
        store.approve(v1, "teacher")  # rollback by approving the older revision
        self.assertEqual(store.latest_approved("physics_heat:heat")["revision"], v1)
        with self.assertRaisesRegex(ValueError, "invalid_board"):
            store.submit("physics_heat:heat", {"schema": "bad"})
        with sqlite3.connect(store.path) as conn:
            conn.execute("UPDATE guided_specs SET spec=? WHERE revision=?", (json.dumps({"tampered": True}), v1))
        with self.assertRaisesRegex(ValueError, "spec_corrupt"):
            store.latest_approved("physics_heat:heat")

    def test_cli_validate_submit_approve_latest(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        spec_path = root / "spec.json"
        spec_path.write_text(json.dumps(GOOD), encoding="utf-8")
        self.assertEqual(cli.main(["validate", "--spec", str(spec_path)]), 0)
        bad_path = root / "bad.json"
        bad_path.write_text(json.dumps({"schema": "bad"}), encoding="utf-8")
        self.assertEqual(cli.main(["validate", "--spec", str(bad_path)]), 1)
        db = root / "boards.sqlite"
        self.assertEqual(cli.main(["submit", "--db", str(db), "--key", "physics_heat:heat",
                                   "--spec", str(spec_path)]), 0)
        from contextlib import redirect_stdout
        import io
        buf = io.StringIO()
        with redirect_stdout(buf), patch.object(cli.spec_mod, "GuidedBoardStore", spec_mod.GuidedBoardStore):
            cli.main(["latest", "--db", str(db), "--key", "physics_heat:heat"])
        self.assertEqual(buf.getvalue().strip(), "not_found")
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(["submit", "--db", str(db), "--key", "physics_heat:heat", "--spec", str(spec_path)])
        revision = buf.getvalue().strip()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["approve", "--db", str(db), "--revision", revision,
                                       "--reviewer", "teacher"]), 0)
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["latest", "--db", str(db), "--key", "physics_heat:heat"]), 0)
        row = json.loads(buf.getvalue())
        self.assertEqual(row["revision"], revision)
        self.assertEqual(row["spec"], GOOD)


if __name__ == "__main__":
    unittest.main()
