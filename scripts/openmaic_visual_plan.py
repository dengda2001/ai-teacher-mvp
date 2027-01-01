"""Generate, validate and manually review isolated visual plan candidates."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from api.config import load_env_file
from app import openmaic_visual_plan as visual
from scripts.openmaic_guided_spec import _course


def read(path):
    return path and json.loads(path.read_text(encoding="utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("generate", "validate", "submit", "approve", "latest"))
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--context", type=Path)
    source.add_argument("--source", type=Path)
    parser.add_argument("--course")
    parser.add_argument("--target")
    parser.add_argument("--language", choices=("zh", "en"), default="zh")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--spec", type=Path)
    parser.add_argument("--revision")
    parser.add_argument("--reviewer")
    args = parser.parse_args(argv)
    try:
        context = read(args.context) if args.context else visual.build_context(
            _course(read(args.source), args.course), args.target, args.language)
        if args.command == "generate":
            load_env_file()
            report = visual.generate_context(context, args.out)
            args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
            visual.guided._save(args.out / "context.json", context)
            report["context"] = str(args.out / "context.json")
            if report["status"] == "generated":
                path = args.out / "candidate.json"
                visual.guided._save(path, report.pop("spec"))
                report["candidate"] = str(path)
            visual.guided._save(args.out / "report.json", report)
            print(json.dumps(report, ensure_ascii=False))
            return int(report["status"] != "generated")
        if args.command == "validate":
            visual.validate_spec(read(args.spec), context)
            print("ok")
            return 0
        store = visual.VisualPlanStore(args.out / "reviews.sqlite", context)
        if args.command == "submit":
            print(store.submit(store.key, read(args.spec)))
        elif args.command == "approve":
            store.approve(args.revision, args.reviewer)
            print("approved")
        else:
            row = store.latest_approved(store.key)
            print(json.dumps(row, ensure_ascii=False))
            return int(row is None)
        return 0
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        print("blocked", str(exc) if type(exc) is ValueError else type(exc).__name__)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
