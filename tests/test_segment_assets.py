"""讲解段公式/图示归属：KP 级资产只在唯一的讲解段展示，不在每段重复。"""
from __future__ import annotations

import unittest
from pathlib import Path
from xml.etree import ElementTree

from api.view import map_equations, map_visuals
from app.ch23_source import CHAPTER_CODE


def _context_pack() -> dict:
    return {
        "blocks": [
            {"id": 1, "text": "Current transfers energy to a conductor."},
            {"id": 2, "text": "Power is the rate of energy transfer."},
            {"id": 3, "text": "P = VI = I²R\nW = Pt = I²Rt"},
            {"id": 4, "text": "Symbols and units: Current I ampere; Voltage V volt."},
            {"id": 5, "text": "The graphs show current against voltage for an ohmic conductor."},
            {"id": 6, "text": "Connect the fixed supply, switch, rheostat, ammeter and filament bulb in series."},
        ],
        "equations": [
            {
                "id": 1,
                "plain": "P = VI = I²R\nW = Pt = I²Rt",
                "format": 0,
            },
            {
                "id": 2,
                "plain": "E = Pt",
                "format": 0,
            },
        ],
        "visuals": [
            {
                "id": 1,
                "kind": 0,
                "path": "assets/ohmic.svg",
                "description": "Figure 23.1 · Ohmic resistor Equal voltage steps give equal increases in current.",
            },
            {
                "id": 2,
                "kind": 1,
                "path": "assets/circuit.html",
                "description": "Measuring the current through a filament bulb and the voltage across it using a rheostat and an ammeter.",
            },
        ],
    }


def _segments() -> list[dict]:
    return [
        {"segment_id": "s1", "block_ids": [1, 2]},
        {"segment_id": "s2", "block_ids": [3, 4]},
        {"segment_id": "s3", "block_ids": [5, 6]},
    ]


class SegmentAssetOwnershipTest(unittest.TestCase):
    def test_standalone_ch23_graphs_retain_svg_attribute_case(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for index in (1, 2, 3):
            with self.subTest(figure=index):
                path = Path("assets") / f"{CHAPTER_CODE}_{index}_svg.svg"
                source = (root / path).read_bytes()
                self.assertEqual(source, (root / "frontend/public" / path).read_bytes())
                svg = ElementTree.fromstring(source)
                self.assertEqual(svg.get("viewBox"), "0 0 252 182")
                patterns = svg.findall(".//{http://www.w3.org/2000/svg}pattern")
                self.assertTrue(patterns)
                for pattern in patterns:
                    self.assertEqual(pattern.get("patternUnits"), "userSpaceOnUse")

    def test_matching_equation_only_in_owning_segment(self) -> None:
        pack = _context_pack()
        segments = _segments()
        texts = [
            [row["text"] for row in map_equations(
                pack, segments[index], segments=segments, segment_index=index
            )]
            for index in range(len(segments))
        ]
        self.assertEqual(texts[0], ["E = Pt"])
        self.assertEqual(texts[1], ["P = VI = I²R\nW = Pt = I²Rt"])
        self.assertEqual(texts[2], [])

    def test_unmatched_equation_falls_back_to_first_segment_only(self) -> None:
        pack = _context_pack()
        pack["equations"] = [{"id": 9, "plain": "Q = It", "format": 0}]
        segments = _segments()
        counts = [
            len(map_equations(pack, segments[index], segments=segments, segment_index=index))
            for index in range(len(segments))
        ]
        self.assertEqual(counts, [1, 0, 0])

    def test_visual_assigned_by_description_keywords(self) -> None:
        pack = _context_pack()
        segments = _segments()
        ids = [
            [row["id"] for row in map_visuals(
                pack, segments[index], segments=segments, segment_index=index
            )]
            for index in range(len(segments))
        ]
        self.assertEqual(ids, [[], [], ["v_1", "v_2"]])

    def test_visual_without_match_only_in_first_segment(self) -> None:
        pack = _context_pack()
        pack["visuals"] = [
            {
                "id": 7,
                "kind": 0,
                "path": "assets/other.svg",
                "description": "Unrelated decorative picture.",
            }
        ]
        segments = _segments()
        counts = [
            len(map_visuals(pack, segments[index], segments=segments, segment_index=index))
            for index in range(len(segments))
        ]
        self.assertEqual(counts, [1, 0, 0])

    def test_explicit_block_id_still_filters_by_segment(self) -> None:
        pack = _context_pack()
        pack["equations"] = [
            {"id": 5, "block_id": 3, "plain": "X = Y", "format": 0}
        ]
        segments = _segments()
        counts = [
            len(map_equations(pack, segments[index], segments=segments, segment_index=index))
            for index in range(len(segments))
        ]
        self.assertEqual(counts, [0, 1, 0])


if __name__ == "__main__":
    unittest.main()
