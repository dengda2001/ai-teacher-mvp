"""EventType 解析测试。"""
from __future__ import annotations

import unittest

from runtime.teaching.events import EventType, get_event_type


class EventTypeTest(unittest.TestCase):
    def test_parses_known_string(self) -> None:
        self.assertIs(get_event_type({"type": "submit"}), EventType.SUBMIT)
        self.assertIs(get_event_type({"type": EventType.QUESTION}), EventType.QUESTION)

    def test_unknown_type_raises(self) -> None:
        with self.assertRaises(ValueError):
            get_event_type({"type": "wat"})

    def test_missing_type_raises(self) -> None:
        with self.assertRaises(ValueError):
            get_event_type({})


if __name__ == "__main__":
    unittest.main()
