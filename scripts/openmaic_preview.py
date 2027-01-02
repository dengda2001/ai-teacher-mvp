"""Export deterministic, unreviewed OpenMAIC rehearsal material without publishing."""
import argparse
import json
from pathlib import Path

from app.lesson_plan import build_default_plan
from app.openmaic_scenes import build_kp_input_from_t43_plan, generate_scene_plans, load_annotations
from app.source_units import read_source_structure

ROOT = Path(__file__).resolve().parents[1]
COURSES = {
    "physics_heat": ("data/source/ch23.html", "heat"),
    "maths_circles": ("data/source/new-book/Maths/3. length_area_volume.html", "circles"),
}


def course_input(course_id):
    source, target = COURSES[course_id]
    structure = read_source_structure(ROOT / source, root=ROOT)
    annotations = load_annotations(ROOT / "tests/fixtures/openmaic_scenes" / f"{course_id}.annotations.json")
    return build_kp_input_from_t43_plan(build_default_plan(structure), structure, target, annotations,
                                        source_bytes=(ROOT / source).read_bytes())


def preview():
    courses = []
    for course_id in COURSES:
        kp = course_input(course_id)
        result = generate_scene_plans(kp)
        if not result["ok"]:
            raise ValueError(result["rejected"])
        courses.append(dict(course_id=course_id, course_version="preview-1", status="preview",
                            source=kp["source"], target=kp["target"], plans=result["plans"]))
    return {"contractVersion": "0.35.0", "courses": courses}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(preview(), ensure_ascii=False, indent=2), encoding="utf-8")
