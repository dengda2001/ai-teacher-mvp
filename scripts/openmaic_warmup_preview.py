"""Build the MAIC-15D-0 warm-up preview (native single quiz before heat practice).

Source defaults to the 15A teacher-script preview (independent of 15C/15C-2).
Output: data/openmaic.local/maic15-warmup/preview.json. Import with MAIC_FOCUS=1
into the isolated 3101 runtime prepared with scripts/openmaic_inject_warmup.mjs.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

from app import openmaic_warmup as warmup
from scripts import openmaic_pilot as pilot

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/openmaic.local/maic15-script/preview.json"
OUT = ROOT / "data/openmaic.local/maic15-warmup"
COURSE_ID = "physics_heat"


def build(document: dict, spec: dict = warmup.WARMUP, course_id: str = COURSE_ID) -> dict:
    result = copy.deepcopy(document)
    course = next((item for item in result.get("courses", []) if item.get("course_id") == course_id), None)
    if course is None:
        raise ValueError("course_missing")
    plan = warmup.insert_warmup(course, spec)
    course["report"] = dict(course.get("report") or {}, warmup=dict(
        kp_id=plan["kp_id"], role="warmup", scene_id=plan["scene"]["id"],
        question_id=plan["warmup"]["question_id"], version=plan["warmup"]["version"],
        options=len(plan["scene"]["content"]["questions"][0]["options"]),
        anchors=copy.deepcopy(spec["anchors"]),
        before_role=spec["before_role"], formal_events=False, preview_only=True,
    ))
    return result


def main(source: Path = SOURCE, out: Path = OUT, course_id: str = COURSE_ID) -> Path:
    document = json.loads(Path(source).read_text(encoding="utf-8"))
    preview = build(document, warmup.WARMUP, course_id)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    pilot.save(out / "preview.json", preview)
    course = next(item for item in preview["courses"] if item["course_id"] == course_id)
    warm = next(plan for plan in course["plans"] if plan["kp_id"] == warmup.WARMUP["kp_id"] and plan["role"] == "warmup")
    print(out / "preview.json", len(course["plans"]), warm["scene"]["id"], warm["scene"]["order"])
    return out / "preview.json"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--course", default=COURSE_ID)
    args = parser.parse_args()
    main(args.source, args.out, args.course)
