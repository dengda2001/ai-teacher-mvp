"""Record a human decision for one previously inspected local preview revision."""
import argparse
from pathlib import Path

from app.openmaic_auto_author import load_verified
from app.openmaic_auto_review import AutoReview
from scripts.openmaic_auto_preview import compile_candidate
from app.openmaic_new_book import ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate-dir", required=True, type=Path)
    parser.add_argument("--page", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--decision", required=True, choices=["approved", "rejected"])
    args = parser.parse_args()
    plan = compile_candidate(args.candidate_dir, args.page, args.target, rehearsal=True)
    if plan["board"]["reviewRevision"] != args.revision:
        parser.error("preview changed, inspect the current revision")
    context, spec, report = load_verified(args.candidate_dir, ROOT / args.page)
    review = AutoReview(args.candidate_dir, context, spec, report["version"])
    review.decide(args.revision, args.reviewer, args.decision)
    print(review.revision, review.status())


if __name__ == "__main__":
    main()
