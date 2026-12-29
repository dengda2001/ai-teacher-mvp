"""Isolated rehearsal using temporary reviews only. Never updates production pointers."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.openmaic_conversion import Lessons, PILOTS
from app.openmaic_new_book import NewBook


def rehearsal():
    courses = []
    with TemporaryDirectory() as tmp:
        book = NewBook(Path(tmp) / "local.sqlite")
        index = {f["path"]: f for f in book.sync()["files"]}
        lessons = Lessons(book)
        for (path, target), name in PILOTS.items():
            entry = index[path]
            book.approve(entry["revision"], "local-rehearsal-only")
            draft = lessons.draft(path, target)
            lessons.approve(draft, "local-rehearsal-only")
            lesson = lessons.approved(path, target)
            courses.append(dict(course_id=name, status="preview", rehearsal_sha256=lesson["revision"],
                                source=dict(path=path, sha256=entry["sha256"], revision=entry["revision"]),
                                plans=lesson["plans"]))
    return dict(contractVersion="0.35.0", courses=courses)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.write_text(json.dumps(rehearsal(), ensure_ascii=False), encoding="utf-8")
