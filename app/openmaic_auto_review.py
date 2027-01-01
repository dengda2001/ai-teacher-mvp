"""Local content-bound teacher decisions, separate from classroom publication."""
from contextlib import closing
from pathlib import Path
import sqlite3
import time

from app import openmaic_auto_author as author
from app import openmaic_svg as svg
from app import openmaic_visual_plan as visual
from app.openmaic_new_book import _sha


def dependencies():
    files = [Path(m.__file__) for m in (author, author.source, visual, svg, svg.board)]
    files += [svg.TEMPLATE, Path(__file__).parents[1] / "scripts/openmaic_auto_preview.py",
              Path(__file__).parents[1] / "scripts/openmaic_inject_teaching.mjs"]
    return {**{p.name: _sha(p.read_text()) for p in files},
            **{p: _sha(author.guided.read_prompt(p)) for p in (author.PROMPT, visual.PROMPT_PATH)},
            "model": author.guided.MODEL}


class AutoReview(visual.VisualPlanStore):
    def __init__(self, directory, context, candidate, version):
        super().__init__(Path(directory) / "reviews.sqlite",
                         dict(context, candidateVersion=version, dependencies=dependencies()))
        self.revision = self.submit(self.key, candidate)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS auto_decisions(
                revision TEXT PRIMARY KEY, decision TEXT NOT NULL, reviewer TEXT NOT NULL,
                created_at INTEGER NOT NULL)""")

    def status(self):
        if self.get(self.revision)["kp_key"] != self.key:
            raise ValueError("context_mismatch")
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT decision,reviewer FROM auto_decisions WHERE revision=?",
                             (self.revision,)).fetchone()
        if not row:
            return "pending"
        decision, reviewer = row
        if decision == "approved":
            record = self.latest_approved(self.key)
            if not record or (record["revision"], record["reviewer"]) != (self.revision, reviewer):
                raise ValueError("approval_mismatch")
        elif decision != "rejected":
            raise ValueError("unknown_decision")
        return decision

    def decide(self, revision, reviewer, decision):
        if (revision != self.revision or decision not in ("approved", "rejected")
                or not reviewer.strip() or self.status() != "pending"):
            raise ValueError("invalid_review")
        with closing(sqlite3.connect(self.path)) as db, db:
            stamp = int(time.time() * 1000)
            db.execute("INSERT INTO auto_decisions VALUES(?,?,?,?)",
                       (revision, decision, reviewer.strip(), stamp))
            if decision == "approved":
                db.execute("INSERT INTO guided_spec_approvals(revision,reviewer,created_at) VALUES(?,?,?)",
                           (revision, reviewer.strip(), stamp))
