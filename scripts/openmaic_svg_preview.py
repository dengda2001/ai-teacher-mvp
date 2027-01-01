"""Build an isolated preview from a visual-plan candidate and its source course."""
import argparse
import json
from pathlib import Path

from app import openmaic_svg as svg
from scripts import openmaic_pilot as pilot


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--course", required=True)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    destination = args.out / "preview.json"
    if args.source.resolve() == destination.resolve():
        parser.error("output_must_be_isolated")
    document = read(args.source)
    course = next((c for c in document["courses"] if c["course_id"] == args.course), None)
    if not course:
        parser.error("course_missing")
    result = svg.preview(course, read(args.candidate_dir / "candidate.json"),
                         read(args.candidate_dir / "context.json"))
    args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
    if result["status"] != "preview":
        pilot.save(args.out / "report.json", result)
        parser.error(str(result["errors"]))
    plan = result["plan"]
    index = next(i for i, p in enumerate(course["plans"])
                 if p["role"] == "intro" and p["kp_id"] == plan["kp_id"])
    course["plans"].insert(index + 1, plan)
    pilot.finish(course, {})
    document["courses"] = [course]
    pilot.save(destination, document)
    pilot.save(args.out / "report.json", dict(status="preview", board=plan["board"], scene=plan["scene"]["id"]))
    print(destination, plan["scene"]["id"], plan["board"]["parts"])


if __name__ == "__main__":
    main()
