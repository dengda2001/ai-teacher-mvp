"""Offline, review-only New Book image rehearsal. One isolated output per target."""
import argparse
from pathlib import Path

from app import openmaic_visual_source as source
from scripts.openmaic_pilot import finish, save
from scripts.openmaic_svg_preview import read


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--course", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--lock", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    document = read(args.source)
    course = next(c for c in document["courses"] if c["course_id"] == args.course)
    args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
    if any(args.out.iterdir()):
        parser.error("fresh_output_required")
    result = source.preview(course, args.target, args.index,
                            locked=read(args.lock) if args.lock else None)
    for key in ("evidence", "context", "spec"):
        if key in result:
            save(args.out / (key+".json"), result.pop(key))
    if result["status"] == "preview":
        pos = next(i for i, p in enumerate(course["plans"])
                   if p["role"] == "intro" and p["kp_id"] == args.target)
        course["plans"].insert(pos+1, result.pop("plan"))
        finish(course, {})
        document["courses"] = [course]
        save(args.out / "preview.json", document)
    save(args.out / "report.json", result)
    print(args.target, result)
    if result["status"] == "fallback":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
