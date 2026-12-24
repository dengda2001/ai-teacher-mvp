"""Shared checks and source-only reading for ordinary teaching turns."""
from __future__ import annotations

import re
from typing import Any


def incomplete(text: str) -> bool:
    # Only reject observable truncation or an unanswered closing prompt.
    tail = (text or "").strip().rstrip('”’"」』*_')
    return not tail or bool(re.search(
        r"[?？:：,，、=+×÷…]$|\.{3}$|(?:请你|请同学们|你来)(?:回答|试试|算一算|想一想)[^。！？.]*[。！.]?$",
        tail,
    ))


def source_reading(kp: dict[str, Any], material: dict[str, Any]) -> str:
    title = str(kp.get("title") or "当前知识点")
    segment = material.get("segment") or {}
    ids = set(segment.get("block_ids") or [])
    parts = []
    for block in material.get("blocks") or []:
        if ids and block.get("id") not in ids:
            continue
        text = str(block.get("text") or "").strip()
        if not text or block.get("kind") in (0, 1):
            continue
        ref = block.get("code") or block.get("ordinal") or block.get("id")
        location = f" · {ref}" if ref is not None else ""
        parts.append(f"教材原文《{title}》{location}\n\n{text}")
    return "\n\n".join(parts)


def fallback_reading(kp: dict[str, Any], material: dict[str, Any]) -> str:
    title = kp.get("title") or "当前知识点"
    return source_reading(kp, material) or f"《{title}》缺少本段教材正文，现有资料不足以完整解释。"
