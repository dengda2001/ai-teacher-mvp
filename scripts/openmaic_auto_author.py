"""Generate an isolated, unapproved Chinese lesson candidate from a New Book KP."""
import argparse
import json

from api.config import load_env_file
from app.openmaic_auto_author import generate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--image-index", type=int, default=0)
    parser.add_argument("--language", choices=["zh"], default="zh")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    load_env_file()
    report = generate(args.source, args.target, args.out, image_index=args.image_index)
    print(json.dumps(report, ensure_ascii=False))
    return int(report["status"] != "generated")


if __name__ == "__main__":
    raise SystemExit(main())
