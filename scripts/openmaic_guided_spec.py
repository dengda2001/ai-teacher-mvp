"""CLI for MAIC-15C-2D guided-board spec candidates and teacher review store.

Examples:
    python -m scripts.openmaic_guided_spec generate --target filament
    python -m scripts.openmaic_guided_spec validate --spec path.json
    python -m scripts.openmaic_guided_spec submit --key physics_heat:heat --spec path.json
    python -m scripts.openmaic_guided_spec approve --revision <rev> --reviewer teacher
    python -m scripts.openmaic_guided_spec latest --key physics_heat:heat
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from api.config import load_env_file
from app import openmaic_guided_board as guided
from app import openmaic_guided_spec as spec_mod

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/openmaic.local/maic15-script/preview.json"
OUT = ROOT / "data/openmaic.local/maic15-guided-specs"
DB = ROOT / "data/openmaic.local/guided-boards.sqlite"


def _course(document: dict, course_id: str) -> dict:
    course = next((item for item in document.get("courses", []) if item.get("course_id") == course_id), None)
    if course is None:
        raise ValueError("course_missing")
    return course


def generate_candidate(source: Path = SOURCE, course_id: str = "physics_heat",
                       target: str = "heat", out: Path = OUT) -> dict:
    course = _course(json.loads(Path(source).read_text(encoding="utf-8")), course_id)
    load_env_file()
    result = spec_mod.generate(course, target, out)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    report = {
        "course_id": course_id,
        "target": target,
        "status": result["status"],
        "errors": result.get("errors", []),
        "usage": result.get("usage"),
        "model": result.get("model"),
    }
    if result["status"] == "generated":
        candidate = out / f"{course_id}.{target}.candidate.json"
        candidate.write_text(json.dumps(result["spec"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        report["candidate"] = str(candidate)
    (out / f"{course_id}.{target}.report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate")
    gen.add_argument("--source", type=Path, default=SOURCE)
    gen.add_argument("--course", default="physics_heat")
    gen.add_argument("--target", required=True)
    gen.add_argument("--out", type=Path, default=OUT)

    val = sub.add_parser("validate")
    val.add_argument("--spec", type=Path, required=True)

    sub_cmd = sub.add_parser("submit")
    sub_cmd.add_argument("--db", type=Path, default=DB)
    sub_cmd.add_argument("--key", required=True)
    sub_cmd.add_argument("--spec", type=Path, required=True)

    approve = sub.add_parser("approve")
    approve.add_argument("--db", type=Path, default=DB)
    approve.add_argument("--revision", required=True)
    approve.add_argument("--reviewer", required=True)

    latest = sub.add_parser("latest")
    latest.add_argument("--db", type=Path, default=DB)
    latest.add_argument("--key", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            report = generate_candidate(args.source, args.course, args.target, args.out)
            print(json.dumps(report, ensure_ascii=False))
            return 0 if report["status"] == "generated" else 1
        if args.command == "validate":
            spec = json.loads(args.spec.read_text(encoding="utf-8"))
            guided.validate_spec(spec)
            print("ok")
            return 0
        store = spec_mod.GuidedBoardStore(args.db)
        if args.command == "submit":
            spec = json.loads(args.spec.read_text(encoding="utf-8"))
            print(store.submit(args.key, spec))
            return 0
        if args.command == "approve":
            store.approve(args.revision, args.reviewer)
            print("approved")
            return 0
        row = store.latest_approved(args.key)
        if row is None:
            print("not_found")
            return 1
        print(json.dumps(row, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        reason = str(exc) if isinstance(exc, ValueError) and len(str(exc)) <= 80 else type(exc).__name__
        print("blocked", reason)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
