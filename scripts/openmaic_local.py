"""Isolated loopback rehearsal. Synthetic review records never enter a production DB."""
import argparse
import json
import secrets
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path

from api.app import create_app
from api.dev_components import DevGrader, DevPlanner, DevTeacher
from api.openmaic import Gateway
from app.ch23_source import CHAPTER_CODE
from app.course_import import stage_course
from app.openmaic_authoring import Slot
from app.openmaic_rollout import Rollout
from app.seed import seed_ch23
from llm.types import LLMResponse, LLMUsage
from scripts.openmaic_preview import COURSES, course_input

CHAPTERS = {"physics_heat": CHAPTER_CODE, "maths_circles": "maths-circles"}


class OfflineProvider:
    model = "local-rehearsal-only"

    def complete(self, request):
        return LLMResponse('{"speech":"先预测，再对照教材检查你的想法。"}',
                           self.model, LLMUsage(12, 5))


def queue_at(directory):
    slot = Slot("rehearsal-only", OfflineProvider(), 1, 2)
    return Rollout(directory / "authoring.sqlite", slot), slot


def stage_maths(db):
    code = CHAPTERS["maths_circles"]
    kp = course_input("maths_circles")
    plan = dict(chapter_id=code, sha256=kp["source"]["sha256"], skills=["circles"],
                practice={}, ordinal=2, subject_code="maths", subject_name="Maths")
    content = dict(chapter=dict(id=code, title="Circles", rel_path=COURSES["maths_circles"][0]),
                   knowledge_points=[dict(id=code+"#circles", chapter_id=code, anchor="circles",
                                          title="Circles", ordinal=1)],
                   lesson_blocks=[], equations=[], visuals=[])
    result = stage_course(db, dict(content=content, plan=plan, candidate=[], worked_example=[]))
    if not result["plan_version_id"]:
        raise ValueError("maths plan missing")
    db.execute("UPDATE chapter SET status=1 WHERE id=?", (result["chapter_id"],))
    return code


def prepare(directory):
    directory.mkdir(mode=0o700, exist_ok=False)
    path = directory / "teaching.sqlite"
    seed_ch23(path)
    with closing(sqlite3.connect(path)) as db, db:
        stage_maths(db)
        db.execute("INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) VALUES(1,2,10,1,?)",
                   (int(time.time()*1000),))
    queue, slot = queue_at(directory)
    courses = []
    for book, chapter in CHAPTERS.items():
        kp = course_input(book)
        rev = queue.submit(book, {chapter: [kp]}, 1000000)
        while queue.work(rev, slot):
            pass
        queue.review(rev, "local-simulation", "Offline rehearsal only. No human approval.")
        queue.publish(rev)
        queue.internal(book, "1", chapter, ["2"], evidence="isolated simulation, not acceptance")
        row = queue.published(book)
        courses.append(dict(course_id=book, course_version=rev, status="preview",
                            source=kp["source"], target=kp["target"], plans=row["plans"],
                            rehearsal_sha256=row["export_hash"]))
    preview = directory / "preview.json"
    preview.write_text(json.dumps(dict(contractVersion="0.35.0", courses=courses), ensure_ascii=False))
    print(preview)


def build_app(directory):
    if not all((directory / item).is_file() and not (directory / item).is_symlink()
               for item in ("teaching.sqlite", "authoring.sqlite", "preview.json", "runtime.json")):
        raise ValueError("prepare and import both courses first")
    queue, _ = queue_at(directory)
    runtime = json.loads((directory / "runtime.json").read_text())
    if [c["course_id"] for c in runtime] != list(CHAPTERS):
        raise ValueError("invalid Runtime course inventory")
    courses, scenes = {}, {}
    for course in runtime:
        book = course["course_id"]
        row = queue.published(book)
        segments = course["segments"]
        if (row["export_hash"] != course.get("rehearsal_sha256")
                or course["source"] != row["chapters"][CHAPTERS[book]][0]["source"]
                or [(s["scene"], s["segment"], s["type"]) for s in segments] !=
                   [(p["scene"]["id"], p["segment_id"], p["scene"]["type"]) for p in row["plans"]]):
            raise ValueError("reimport the exact rehearsal revision")
        courses[book] = {str(row["revision"]): course["id"]}
        scenes[course["id"]] = {s["scene"]: s["runtimeScene"] for s in segments}
        if len(set(scenes[course["id"]].values())) != len(segments):
            raise ValueError("invalid Runtime scene inventory")
    app = create_app(str(directory / "teaching.sqlite"), auto_seed=False, load_environment=False,
                     teacher=DevTeacher(), grader=DevGrader(), planner=DevPlanner(),
                     session_secret=secrets.token_hex(32), trace_path=str(directory / "trace.jsonl"),
                     allowed_origins=["http://127.0.0.1:5173", "http://localhost:5173"])
    app.state.openmaic = Gateway(queue, courses, runtime_scenes=scenes)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["prepare", "serve"])
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18109)
    args = parser.parse_args()
    root = args.directory.resolve()
    if root.parent not in {Path(tempfile.gettempdir()).resolve(), Path("/tmp").resolve()}:
        parser.error("use a new directory immediately below the temporary root")
    if args.operation == "prepare":
        prepare(root)
    else:
        import uvicorn
        uvicorn.run(build_app(root), host="127.0.0.1", port=args.port)
