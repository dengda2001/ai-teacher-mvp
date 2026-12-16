"""按教材源 HTML 抽取「讲义结构化块」，供 seed 和前端按原格式渲染。

输出：data/lesson_struct.json，结构为 {anchor: [block, ...]}。
- 覆盖所有 section（含 formula-sheet 公式汇总）
- 保留列表/表格/公式结构，保留 <sub>/<sup> 语义（用 _{...}/^{...}）
- 不收集例题/练习题正文（它们由 seed 作为 item/item_version 导入）
- 保留 teaching 里的可选 details 扩展

用法：
    .venv/bin/python scripts/extract_lesson_struct.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ch23_source import SRC, lesson_blocks_json, parse_ch23  # noqa: E402

OUT = ROOT / "data" / "lesson_struct.json"


def main() -> int:
    if not SRC.exists():
        print(f"missing source: {SRC}", file=sys.stderr)
        return 1
    parsed = parse_ch23(SRC)
    payload = lesson_blocks_json(parsed)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for anchor, blocks in payload.items():
        counts: dict[str, int] = {}
        for block in blocks:
            counts[block["type"]] = counts.get(block["type"], 0) + 1
        print(f"{anchor:14s} blocks={len(blocks):2d} {counts}")
    print(f"\nwrote {OUT}")
    print(
        "summary:",
        f"sections={len(parsed['sections'])}",
        f"blocks={sum(len(s['blocks']) for s in parsed['sections'])}",
        f"visuals={len(parsed['visuals'])}",
        f"examples={len(parsed['examples'])}",
        f"questions={len(parsed['questions'])}",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
