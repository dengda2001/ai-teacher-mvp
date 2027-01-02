import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from app.openmaic_authoring import LEASE, Authoring, Slot
from llm.types import LLMError, LLMResponse, LLMUsage
from tests.test_openmaic_scenes import MATHS_SRC, PHYSICS_SRC, _kp_input


class FakeProvider:
    model = "offline"

    def __init__(self):
        self.calls = 0
        self.failures = 0

    def complete(self, request):
        self.calls += 1
        if self.failures:
            self.failures -= 1
            raise LLMError("secret", retryable=True)
        return LLMResponse('{"speech":"你观察到什么？"}', self.model, LLMUsage(12, 5))


class AuthoringTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "queue.sqlite"
        self.now = 1000
        self.queue = Authoring(self.path, clock=lambda: self.now)
        self.provider = FakeProvider()
        self.slot = Slot("offline", self.provider, 1, 2)
        self.chapters = {"physics": [_kp_input(PHYSICS_SRC, "heat", "physics_heat.annotations.json")[0]]}

    def drain(self, revision):
        while self.queue.work(revision, self.slot):
            pass
        return self.queue.preview(revision)

    def test_layout_change_creates_new_draft_without_mutating_previous(self):
        with patch("app.openmaic_slide.LAYOUT_VERSION", "previous"):
            old = self.queue.submit("book", self.chapters, 1000000)
            original = self.drain(old)
        current = self.queue.submit("book", self.chapters, 1000000)
        self.assertNotEqual(current, old)
        self.assertEqual(current, self.queue.submit("book", self.chapters, 1000000))
        self.assertEqual(original, self.queue.preview(old))

    def test_two_courses_idempotent_review_regenerate_and_rollback(self):
        self.chapters["maths"] = [_kp_input(MATHS_SRC, "circles", "maths_circles.annotations.json")[0]]
        with ThreadPoolExecutor(3) as pool:
            revisions = list(pool.map(lambda _: self.queue.submit("book", self.chapters, 1000000), range(3)))
        self.assertEqual(len(set(revisions)), 1)
        rev = revisions[0]
        row = self.drain(rev)
        self.assertEqual(row["blockers"], [])
        self.assertEqual(row["spent"], 12 * 22)
        self.assertEqual(self.provider.calls, 12)
        with self.assertRaises(ValueError):
            self.queue.publish(rev)
        self.queue.review(rev, "teacher", "checked")
        with ThreadPoolExecutor(3) as pool:
            self.assertEqual(list(pool.map(self.queue.publish, revisions)), revisions)
        self.assertEqual(sum(e["kind"] == "published" for e in self.queue.preview(rev)["events"]), 1)
        child = self.queue.regenerate(rev, [row["jobs"][0]["key"]], 1000000)
        changed = self.drain(child)
        self.assertEqual(self.provider.calls, 13)
        self.assertEqual(changed["plans"][1:], row["plans"][1:])
        self.assertNotEqual(changed["plans"][0], row["plans"][0])
        self.assertEqual(self.queue.published("book")["revision"], rev)
        self.queue.review(child, "teacher", "checked")
        self.queue.publish(child)
        self.assertEqual(self.queue.rollback("book"), rev)
        self.assertEqual(Authoring(self.path).published("book")["plans"], row["plans"])

    def test_backoff_partial_failure_and_rejection(self):
        self.provider.failures = 1
        rev = self.queue.submit("book", self.chapters, 1000000, attempts=2)
        row = self.drain(rev)
        self.assertEqual([j["status"] for j in row["jobs"]], ["retryable", "done"])
        self.assertNotIn("secret", json.dumps(row))
        self.now += 1
        self.provider.failures = 1
        failed = self.drain(rev)
        self.assertEqual(failed["jobs"][0]["status"], "failed")
        child = self.queue.regenerate(rev, None, 1000000)
        self.assertEqual(self.drain(child)["plans"][1], row["plans"][0])
        self.queue.review(child, "teacher", "incorrect", False)
        with self.assertRaises(ValueError):
            self.queue.publish(child)

    def test_lease_recovery_and_cancel(self):
        rev = self.queue.submit("book", self.chapters, 1000000)
        job = self.queue.claim(rev, self.slot)
        self.now += 10
        self.assertTrue(self.queue.heartbeat(rev, job["key"], job["lease"]))
        self.now += LEASE
        self.queue = Authoring(self.path, clock=lambda: self.now)
        replacement = self.queue.claim(rev, self.slot)
        self.assertEqual(replacement["key"], job["key"])
        self.assertFalse(self.queue.heartbeat(rev, job["key"], job["lease"]))
        self.queue.cancel(rev)
        self.assertFalse(self.queue.work(rev, self.slot))
        self.assertEqual({j["status"] for j in self.queue.preview(rev)["jobs"]}, {"cancelled"})

    def test_budget_slot_and_missing_usage_stop(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(ValueError, "API_KEY"):
            Slot.configured()
        rev = self.queue.submit("book", self.chapters, 1)
        self.assertEqual(self.drain(rev)["jobs"][0]["error"], "budget")
        self.assertEqual(self.provider.calls, 0)
        child = self.queue.regenerate(rev, None, 1000000)
        with patch.object(self.provider, "complete", return_value=LLMResponse("{}", "offline")) as call:
            row = self.drain(child)
            self.assertEqual(call.call_count, 1)
            self.assertIn("cost_or_model", row["blockers"])
        with self.assertRaises(ValueError):
            self.queue.review(child, "teacher", "checked")
