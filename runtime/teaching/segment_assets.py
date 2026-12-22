"""讲解段公式/图示归属：KP 级资产只归属一个讲解段，避免每段重复或错位。

equation / visual 表目前只挂到 knowledge_point，没有 block_id。规则：
- 有 block_id 的行沿用精确匹配（必须落入当前段）；
- 公式按文本匹配包含它的 lesson_block，归还给该 block 所在的段；
- 图示按描述关键词与各段 blocks 文本的匹配度选择归属段；
- 匹配不到时只归属第一段。
`api/view.py`（下发给前端）和 `runtime/teaching/nodes.py`（交给老师模型的材料）
共用这里的规则，保证“讲到哪段就只看到哪段的图和公式”。
"""
from __future__ import annotations

import re
from typing import Any

VISUAL_STOPWORDS = frozenset(
    {
        "figure", "shows", "shown", "with", "that", "this", "from", "into",
        "through", "across", "their", "where", "which", "when", "each",
        "equal", "steps", "gives", "rises", "origin", "curve", "graph",
        "graphs", "red", "line", "straight", "constant", "against",
    }
)


def segment_block_ids(segment: dict[str, Any] | None) -> set[int]:
    ids: set[int] = set()
    if isinstance(segment, dict):
        for value in segment.get("block_ids") or []:
            try:
                ids.add(int(value))
            except (TypeError, ValueError):
                continue
    return ids


def normalize_match_text(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


def _segment_match_text(
    context_pack: dict[str, Any], segment: dict[str, Any] | None
) -> str:
    ids = segment_block_ids(segment)
    parts: list[str] = []
    for block in context_pack.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        try:
            block_id = int(block.get("id"))
        except (TypeError, ValueError):
            continue
        if block_id in ids:
            parts.append(str(block.get("text") or ""))
    return " ".join(parts).lower()


def _stems(
    text: str, *, stopwords: frozenset[str] = frozenset()
) -> set[str]:
    words = re.findall(r"[a-z]{4,}", text.lower())
    return {word[:5] for word in words if word not in stopwords}


def equation_owner_index(
    context_pack: dict[str, Any],
    segments: list[dict[str, Any]],
    row: dict[str, Any],
) -> int:
    text = normalize_match_text(
        row.get("plain") or row.get("body") or row.get("alt_text") or ""
    )
    if text:
        for index, segment in enumerate(segments):
            ids = segment_block_ids(segment)
            for block in context_pack.get("blocks") or []:
                if not isinstance(block, dict):
                    continue
                try:
                    block_id = int(block.get("id"))
                except (TypeError, ValueError):
                    continue
                if block_id not in ids:
                    continue
                block_text = normalize_match_text(block.get("text") or "")
                if block_text and (text in block_text or block_text in text):
                    return index
    return 0


def visual_owner_index(
    context_pack: dict[str, Any],
    segments: list[dict[str, Any]],
    row: dict[str, Any],
) -> int:
    description = str(row.get("description") or "")
    # Drop figure captions like "Figure 23.1 ·" before keyword matching.
    description = re.sub(
        r"figure\s*\d+(\.\d+)*", " ", description, flags=re.I
    )
    tokens = _stems(description, stopwords=VISUAL_STOPWORDS)
    if not tokens:
        return 0
    best_index = 0
    best_score = 0
    for index, segment in enumerate(segments):
        segment_stems = _stems(_segment_match_text(context_pack, segment))
        score = len(tokens & segment_stems)
        if score > best_score:
            best_index = index
            best_score = score
    return best_index


def row_owner_index(
    context_pack: dict[str, Any],
    segments: list[dict[str, Any]],
    row: dict[str, Any],
    *,
    kind: str,
) -> int | None:
    block_id = row.get("block_id")
    if block_id is not None:
        try:
            wanted = int(block_id)
        except (TypeError, ValueError):
            wanted = None
        if wanted is not None:
            for index, segment in enumerate(segments):
                if wanted in segment_block_ids(segment):
                    return index
            return None
    if kind == "equation":
        return equation_owner_index(context_pack, segments, row)
    return visual_owner_index(context_pack, segments, row)


def rows_for_segment(
    context_pack: dict[str, Any],
    segment: dict[str, Any] | None,
    segments: list[dict[str, Any]] | None,
    segment_index: int,
    *,
    kind: str,
) -> list[dict[str, Any]]:
    """返回属于当前讲解段的原始 equation / visual 行（kind=equation|visual）。"""
    key = "equations" if kind == "equation" else "visuals"
    segment_list = [item for item in (segments or []) if isinstance(item, dict)]
    if not segment_list and isinstance(segment, dict) and segment:
        segment_list = [segment]
        segment_index = 0
    block_ids = segment_block_ids(segment)
    result: list[dict[str, Any]] = []
    for row in context_pack.get(key) or []:
        if not isinstance(row, dict):
            continue
        block_id = row.get("block_id")
        if block_id is None:
            if not segment_list:
                include = segment_index == 0
            else:
                include = (
                    row_owner_index(context_pack, segment_list, row, kind=kind)
                    == segment_index
                )
        elif not block_ids:
            include = True
        else:
            try:
                include = int(block_id) in block_ids
            except (TypeError, ValueError):
                include = True
        if include:
            result.append(row)
    return result
