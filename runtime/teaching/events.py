"""学生输入事件类型。

事件来自 UI/API，`type` 是协议字段，不做文本分类。
这里用字符串枚举保留 JSON 可读性；不要在各节点里直接写 "submit" 等魔法字符串。
"""
from __future__ import annotations

from enum import Enum
from typing import Any


class EventType(str, Enum):
    SUBMIT = "submit"      # 提交答案
    QUESTION = "question"  # 向老师提问
    HINT = "hint"          # 要下一级提示
    CONTINUE = "continue"  # 继续下一段/下一步
    RETRY = "retry"        # 重试同一题
    SKIP = "skip"          # 跳过例题


def get_event_type(event: dict[str, Any]) -> EventType:
    """解析 event.type；未知类型直接报错，不猜。"""
    raw = event.get("type")
    if isinstance(raw, EventType):
        return raw
    try:
        return EventType(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"未知 event.type: {raw!r}") from exc
