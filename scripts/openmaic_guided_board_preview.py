"""Build a guided-board preview from a 15A script preview and any guided-board spec.

Generic entry: any `openmaic-guided-board/1` JSON spec compiles to a native
interactive scene; output defaults to data/openmaic.local/maic15-guided-board/.
The source preview is never modified.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from app import openmaic_guided_board
from scripts import openmaic_pilot as pilot

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/openmaic.local/maic15-script/preview.json"
SPEC = openmaic_guided_board.DEFAULT_SPEC
OUT = ROOT / "data/openmaic.local/maic15-guided-board"
COURSE_ID = "physics_heat"


def build(document: dict, spec: dict, course_id: str = COURSE_ID) -> dict:
    result = copy.deepcopy(document)
    course = next((item for item in result.get("courses", []) if item.get("course_id") == course_id), None)
    if course is None:
        raise ValueError("course_missing")
    board = openmaic_guided_board.insert_board(course, spec)
    pilot.finish(course, {})
    course["report"] = dict(course.get("report") or {}, board_scene=dict(
        kp_id=board["kp_id"], role=board["role"], scene_id=board["scene"]["id"],
        component="guided-board", actions=len(board["scene"]["actions"]),
        parts=board["board"]["parts"], spec_title=spec["title"], preview_only=True,
    ))
    return result


def main(source: Path = SOURCE, spec_path: Path = SPEC, out: Path = OUT,
         course_id: str = COURSE_ID) -> Path:
    document = json.loads(Path(source).read_text(encoding="utf-8"))
    spec = openmaic_guided_board.load_spec(spec_path)
    preview = build(document, spec, course_id)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    pilot.save(out / "preview.json", preview)
    course = next(item for item in preview["courses"] if item["course_id"] == course_id)
    board = next(plan for plan in course["plans"] if plan["kp_id"] == spec["kp_id"] and plan["role"] == "board")
    print(out / "preview.json", len(course["plans"]), board["scene"]["id"], len(board["scene"]["actions"]))
    return out / "preview.json"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--spec", type=Path, default=SPEC)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--course", default=COURSE_ID)
    args = parser.parse_args()
    main(args.source, args.spec, args.out, args.course)
