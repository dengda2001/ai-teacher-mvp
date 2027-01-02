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
from api.student_courses import StudentCourses
from app.ch23_source import CHAPTER_CODE
from app.course_import import stage_course
from app.openmaic_source_choice import public_plans
from app.openmaic_authoring import Slot
from app.openmaic_conversion import PILOTS
from app.openmaic_courses import Courses
from app.openmaic_new_book import NewBook
from app.openmaic_questions import Questions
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


class PendingRehearsal(Rollout):
    """Read two pinned review drafts for the single local test account, without approval or publication."""

    def __init__(self, directory, slot):
        super().__init__(directory / "authoring.sqlite", slot)
        self.pins = json.loads((directory / "pending.json").read_text())

    def select(self, db, tenant, chapter, student):
        if (str(tenant), str(student)) != ("1", "2") or chapter not in self.pins:
            return None
        revision, digest = self.pins[chapter]
        row = self._preview(db, revision)
        if (row["status"] != "review" or row["blockers"] or row["slot"] != self.identity
                or row["export_hash"] != digest or list(row["chapters"]) != [chapter]
                or CHAPTERS.get(row["book"]) != chapter):
            raise ValueError("invalid rehearsal draft")
        return row


def local_row(queue, book):
    if isinstance(queue, PendingRehearsal):
        with queue._transaction() as db:
            return queue.select(db, "1", CHAPTERS[book], "2")
    return queue.published(book)


def queue_at(directory):
    slot = Slot("rehearsal-only", OfflineProvider(), 1, 2)
    if (directory / "pending.json").is_file():
        return PendingRehearsal(directory, slot), slot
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


def prepare(directory, *, focus=False, board=False, sync=False, candidates=None, rehearsal=False):
    if candidates is not None:
        if (rehearsal is not True or set(candidates) != set(CHAPTERS)
                or directory.resolve().parent not in {Path(tempfile.gettempdir()).resolve(), Path("/tmp").resolve()}):
            raise ValueError("explicit isolated rehearsal required")
        from scripts.openmaic_auto_preview import insert_candidate
        board = True
        pins = {}
    directory.mkdir(mode=0o700, exist_ok=False)
    path = directory / "teaching.sqlite"
    seed_ch23(path)
    with closing(sqlite3.connect(path)) as db, db:
        stage_maths(db)
        db.execute("INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) VALUES(1,2,10,1,?)",
                   (int(time.time()*1000),))
    queue, slot = queue_at(directory)
    if board:
        from scripts.openmaic_board_assignment import BoardRollout, heat_board
        queue = BoardRollout(directory / "authoring.sqlite", slot)
    elif focus:
        from scripts.openmaic_focus import FocusRollout, experiment
        queue = FocusRollout(directory / "authoring.sqlite", slot)
    courses = []
    for book, chapter in CHAPTERS.items():
        kp = course_input(book)
        if board and book == "physics_heat":
            heat_board(kp)
        elif focus and book == "physics_heat":
            experiment(kp)
        if candidates is not None:
            page, = [path for (path, anchor), name in PILOTS.items() if name == book and anchor == kp["target"]]
            insert_candidate(kp, candidates[book], page)
        elif sync:
            from scripts.openmaic_board_assignment import add_visual
            add_visual(kp)
        rev = queue.submit(book, {chapter: [kp]}, 1000000)
        while queue.work(rev, slot):
            pass
        if candidates is not None:
            row = queue.preview(rev)
            if row["status"] != "review" or row["blockers"]:
                raise ValueError(("draft blocked", row["blockers"]))
            pins[chapter] = [rev, row["export_hash"]]
        else:
            queue.review(rev, "local-simulation", "Offline rehearsal only. No human approval.")
            queue.publish(rev)
            queue.internal(book, "1", chapter, ["2"], evidence="isolated simulation, not acceptance")
            row = local_row(queue, book)
        courses.append(dict(course_id=book, course_version=rev, status="preview",
                            source=kp["source"], target=kp["target"], plans=public_plans(row["plans"]),
                            rehearsal_sha256=row["export_hash"]))
        if candidates is not None:
            courses[-1].update(rehearsal_only=True, review_status="pending")
    if candidates is not None:
        (directory / "pending.json").write_text(json.dumps(pins))
    preview = directory / "preview.json"
    preview.write_text(json.dumps(dict(contractVersion="0.35.0", courses=courses), ensure_ascii=False))
    print(preview)


class RehearsalBook(NewBook):
    def _paths(self, conn):
        return [path for path, _ in PILOTS]


def assignments(directory):
    """Publish just the two offline pilot targets inside a prepared disposable rehearsal."""
    db = directory / "courses.sqlite"
    config_path = directory / "courses.json"
    if (db.exists() or config_path.exists() or not (directory / "preview.json").is_file()
            or not (directory / "authoring.sqlite").is_file() or db.is_symlink() or config_path.is_symlink()):
        raise ValueError("use a fresh prepared rehearsal")
    queue, _ = queue_at(directory)
    teacher = "本地演练教师"
    repo = Questions(RehearsalBook(db), teacher)
    for entry in repo.book.sync()["files"]:
        repo.book.approve(entry["revision"], teacher)
    courses = []
    for (path, target), book in PILOTS.items():
        repo.lessons.approve(repo.lessons.draft(path, target), teacher)
        row = local_row(queue, book)
        native = dict(chapter=path, kp=target, chapter_id=CHAPTERS[book], revision=row["revision"])
        title, subject = ("电流的热效应", "物理") if book == "physics_heat" else ("圆与扇形", "数学")
        courses.append(dict(id=book, title=title, subject=subject, chapters=[path], native=[native]))
    draft = repo.draft([p for p, _ in PILOTS], targets=PILOTS, actor=teacher)
    revision = repo.publish(draft, actor=teacher)
    config = dict(tenant="1", teacher=teacher, students={"2": "演练学生"}, courses=courses,
                  revision=revision, evidence="isolated rehearsal only; no production acceptance")
    service = Courses(repo, **config)
    service.change(service.teacher, "assign", "2", [
        dict(course=book, revision=revision, chapter=path, kp=target)
        for (path, target), book in PILOTS.items()])
    config_path.write_text(json.dumps(dict(config, db=str(db.resolve())), ensure_ascii=False))
    print(config_path)


class RehearsalGateway(Gateway):
    @staticmethod
    def source_segments(kp):
        # The signed presentation inserts one board within the original first anchor.
        # Compare both original segments to the fixed plan without rewriting that plan.
        ids = Gateway.source_segments(kp)
        if len(ids) >= 3 and ids[1] == kp["target"] + ":visual:sync":
            first, drawing, *rest = kp["segments"]
            if (drawing.get("board", {}).get("component") == "visual-plan"
                    and drawing["sourceRefs"] == first["sourceRefs"]):
                kp = dict(kp, segments=[first, *rest])
                ids = [ids[0], *ids[2:]]
        if kp["target"] == "heat" and len(ids) == 3:
            from scripts.openmaic_board_assignment import BOARD_ID
            first, board, _ = kp["segments"]
            if (ids[1] == BOARD_ID and board.get("board", {}).get("component") == "guided-board"
                    and board["sourceRefs"] == first["sourceRefs"]):
                return [ids[0], ids[2]]
        return ids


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
        row = local_row(queue, book)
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
    app.state.openmaic = RehearsalGateway(queue, courses, runtime_scenes=scenes)
    if (directory / "courses.json").is_file():
        app.state.student_courses = StudentCourses(directory / "courses.json", app.state.openmaic)
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["auto", "prepare", "focus", "sync", "board", "assignments", "serve"])
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18109)
    parser.add_argument("--rehearsal", action="store_true")
    parser.add_argument("--physics", type=Path)
    parser.add_argument("--maths", type=Path)
    args = parser.parse_args()
    root = args.directory.resolve()
    if root.parent not in {Path(tempfile.gettempdir()).resolve(), Path("/tmp").resolve()}:
        parser.error("use a new directory immediately below the temporary root")
    if args.operation == "auto":
        if not (args.rehearsal and args.physics and args.maths):
            parser.error("auto requires --rehearsal --physics DIR --maths DIR")
        prepare(root, candidates=dict(physics_heat=args.physics, maths_circles=args.maths), rehearsal=True)
    elif args.operation in ("prepare", "focus", "sync", "board"):
        prepare(root, focus=args.operation == "focus", board=args.operation in ("sync", "board"), sync=args.operation == "sync")
    elif args.operation == "assignments":
        assignments(root)
    else:
        import uvicorn
        uvicorn.run(build_app(root), host="127.0.0.1", port=args.port)
