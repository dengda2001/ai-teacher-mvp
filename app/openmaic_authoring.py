"""Durable book authoring. All money columns are integer micro-CNY."""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass

from app import openmaic_scenes as scenes
from app import openmaic_slide as slide
from llm.openai_compat import OpenAICompatibleProvider
from llm.types import LLMError, LLMProvider, LLMRequest

LEASE = 180
OUTPUT_LIMIT = 256
CONTRACT = [scenes.SCHEMA, scenes.RULES_VERSION, scenes.UPSTREAM_SNAPSHOT]


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


@dataclass(frozen=True)
class Slot:
    name: str
    provider: LLMProvider
    input_rate: float
    output_rate: float

    def __post_init__(self):
        if not self.name.strip() or not getattr(self.provider, "model", "").strip():
            raise ValueError("authoring slot/model required")
        if any(not math.isfinite(rate) or rate <= 0 for rate in (self.input_rate, self.output_rate)):
            raise ValueError("positive CNY rates per million tokens required")

    @classmethod
    def configured(cls):
        def setting(key):
            value = os.getenv("MAIC_AUTHORING_" + key, "").strip()
            if not value:
                raise ValueError(f"missing MAIC_AUTHORING_{key}")
            return value

        provider = OpenAICompatibleProvider(
            api_key=setting("API_KEY"), base_url=setting("BASE_URL"), model=setting("MODEL")
        )
        return cls("authoring", provider, float(setting("INPUT_RATE")), float(setting("OUTPUT_RATE")))


_SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions(
 revision INTEGER PRIMARY KEY, book TEXT NOT NULL, fingerprint TEXT UNIQUE NOT NULL,
 parent INTEGER, chapters TEXT NOT NULL, status TEXT NOT NULL, budget INTEGER NOT NULL,
 spent INTEGER DEFAULT 0, attempts INTEGER NOT NULL, slot TEXT, previous INTEGER,
 approved_hash TEXT);
CREATE TABLE IF NOT EXISTS jobs(
 revision INTEGER, key TEXT, chapter TEXT, kp TEXT, segment TEXT, status TEXT,
 attempt INTEGER DEFAULT 0, due REAL DEFAULT 0, lease TEXT, error TEXT,
 plan TEXT, inherited INTEGER, PRIMARY KEY(revision,key));
CREATE TABLE IF NOT EXISTS events(revision INTEGER, at REAL, kind TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS live(book TEXT PRIMARY KEY, revision INTEGER);
CREATE TABLE IF NOT EXISTS frozen_books(book TEXT PRIMARY KEY, revision INTEGER);
"""


class Authoring:
    def __init__(self, path, *, clock=time.time):
        self.path = path
        self.clock = clock
        with self._transaction() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _transaction(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def _event(self, db, revision, kind, **detail):
        db.execute("INSERT INTO events VALUES(?,?,?,?)", (revision, self.clock(), kind, _json(detail)))

    @staticmethod
    def _revision(db, revision):
        row = db.execute("SELECT * FROM revisions WHERE revision=?", (revision,)).fetchone()
        if row is None:
            raise ValueError("unknown revision")
        return dict(row)

    @staticmethod
    def _jobs(db, revision):
        return [dict(row) for row in db.execute(
            "SELECT * FROM jobs WHERE revision=? ORDER BY rowid", (revision,)
        )]

    def submit(self, book, chapters, budget, *, parent=None, segments=None, attempts=3):
        if not book.strip() or not chapters or type(budget) is not int or budget <= 0:
            raise ValueError("book, chapters and positive micro-CNY budget required")
        if type(attempts) is not int or not 1 <= attempts <= 10:
            raise ValueError("attempts must be between 1 and 10")
        scopes = {}
        # Canonical JSON sorts mapping keys when persisted. Use the same chapter
        # order on initial submission and regeneration, preserving KP/segment lists.
        for chapter, inputs in sorted(chapters.items()):
            if not chapter.strip() or not inputs:
                raise ValueError("empty chapter")
            targets = set()
            for kp in inputs:
                diagnostics = scenes.validate_kp_input(kp)
                if diagnostics:
                    raise ValueError(diagnostics)
                if kp["target"] in targets:
                    raise ValueError("duplicate chapter target")
                targets.add(kp["target"])
                for segment in kp["segments"]:
                    scope = (chapter, kp["target"], segment["segment_id"])
                    scopes[_digest(scope)] = scope
        selected = set(segments) if segments is not None else set(scopes)
        if not selected or not selected <= scopes.keys() or (not parent and selected != scopes.keys()):
            raise ValueError("invalid regeneration selection")
        fingerprint = _digest([CONTRACT, slide.LAYOUT_VERSION, book, chapters, parent, sorted(selected)])
        with self._transaction() as db:
            old = db.execute("SELECT revision FROM revisions WHERE fingerprint=?", (fingerprint,)).fetchone()
            if old:
                return old[0]
            inherited = {}
            if parent is not None:
                previous = self._revision(db, parent)
                if previous["book"] != book or previous["chapters"] != _json(chapters):
                    raise ValueError("parent mismatch")
                for job in self._jobs(db, parent):
                    if job["status"] in ("queued", "running", "retryable"):
                        raise ValueError("parent still active")
                    if job["status"] == "done":
                        inherited[job["key"]] = job["plan"]
                if scopes.keys() - selected - inherited.keys():
                    raise ValueError("include all unfinished segments")
            revision = db.execute(
                """INSERT INTO revisions(book,fingerprint,parent,chapters,status,budget,attempts)
                   VALUES(?,?,?,?,'draft',?,?)""",
                (book, fingerprint, parent, _json(chapters), budget, attempts),
            ).lastrowid
            for key, scope in scopes.items():
                copy = key not in selected
                db.execute(
                    """INSERT INTO jobs(revision,key,chapter,kp,segment,status,plan,inherited)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (revision, key, *scope, "done" if copy else "queued",
                     inherited[key] if copy else None, parent if copy else None),
                )
            self._event(db, revision, "submitted", changed=sorted(selected), contract=CONTRACT)
            return revision

    def regenerate(self, revision, segments, budget):
        with self._transaction() as db:
            row = self._revision(db, revision)
            if segments is None:
                segments = [j["key"] for j in self._jobs(db, revision) if j["status"] != "done"]
        return self.submit(row["book"], json.loads(row["chapters"]), budget,
                           parent=revision, segments=segments, attempts=row["attempts"])

    def cancel(self, revision):
        with self._transaction() as db:
            row = self._revision(db, revision)
            if row["status"] != "draft":
                raise ValueError("only draft jobs can be cancelled")
            db.execute("""UPDATE jobs SET status='cancelled',lease=NULL WHERE revision=?
                          AND status IN ('queued','running','retryable')""", (revision,))
            self._event(db, revision, "cancelled")

    def heartbeat(self, revision, key, lease):
        with self._transaction() as db:
            now = self.clock()
            return bool(db.execute("""UPDATE jobs SET due=? WHERE revision=? AND key=?
                AND lease=? AND due>? AND status='running'""",
                (now + LEASE, revision, key, lease, now)).rowcount)

    def claim(self, revision, slot):
        if not isinstance(slot, Slot):
            raise ValueError("configured authoring slot required")
        identity = _json([slot.name, slot.provider.model, slot.input_rate, slot.output_rate])
        with self._transaction() as db:
            row = self._revision(db, revision)
            if row["status"] != "draft":
                return None
            if row["slot"] and row["slot"] != identity:
                raise ValueError("slot changed during revision")
            now = self.clock()
            for job in self._jobs(db, revision):
                if job["due"] > now or job["status"] not in ("queued", "running", "retryable"):
                    continue
                key = job["key"]
                if job["status"] == "running":
                    self._event(db, revision, "lease_expired", key=key, attempt=job["attempt"])
                kp = next(k for k in json.loads(row["chapters"])[job["chapter"]] if k["target"] == job["kp"])
                segment = next(s for s in kp["segments"] if s["segment_id"] == job["segment"])
                messages = [
                    {"role": "system", "content": '根据教材写一句简短的引导语，不透露预测答案。仅返回 JSON {"speech":"..."}。'},
                    {"role": "user", "content": _json({k: segment[k] for k in ("title", "intent", "text", "relations")})},
                ]
                # Reserve a conservative UTF-8 byte bound plus chat framing before release.
                estimate = len(_json(messages).encode()) + 128
                reserve = math.ceil(estimate * slot.input_rate + OUTPUT_LIMIT * slot.output_rate)
                reason = None
                if job["attempt"] >= row["attempts"]:
                    reason = "attempt_limit"
                elif row["spent"] + reserve > row["budget"]:
                    reason = "budget"
                if reason:
                    db.execute("UPDATE jobs SET status='failed',error=?,lease=NULL WHERE revision=? AND key=?",
                               (reason, revision, key))
                    self._event(db, revision, reason, key=key, reserve=reserve)
                    continue
                lease = uuid.uuid4().hex
                db.execute("UPDATE revisions SET spent=spent+?,slot=? WHERE revision=?", (reserve, identity, revision))
                db.execute("""UPDATE jobs SET status='running',lease=?,due=?,attempt=attempt+1,error=NULL
                              WHERE revision=? AND key=?""", (lease, now + LEASE, revision, key))
                attempt = job["attempt"] + 1
                self._event(db, revision, "reserved", key=key, attempt=attempt, slot=slot.name,
                            model=slot.provider.model, reserve=reserve, input_estimate=estimate,
                            output_limit=OUTPUT_LIMIT, media=0)
                return dict(key=key, lease=lease, kp=kp, segment=segment, reserve=reserve,
                            attempt=attempt, messages=messages, limit=row["attempts"])
        return None

    def work(self, revision, slot):
        job = self.claim(revision, slot)
        if job is None:
            return False
        started = time.monotonic()
        key = job["key"]
        cost = job["reserve"]
        tokens = None
        error = plan = None
        retry = False
        try:
            response = slot.provider.complete(LLMRequest(
                messages=job["messages"], model=slot.provider.model, max_tokens=OUTPUT_LIMIT,
                response_format="json", metadata={"idempotency_key": f"{revision}:{key}"},
            ))
            usage = response.usage
            tokens = [usage.prompt_tokens, usage.completion_tokens]
            if any(type(n) is not int or n <= 0 for n in tokens):
                error = "usage_missing"
            elif response.model != slot.provider.model:
                error = "model_changed"
            else:
                cost = math.ceil(tokens[0] * slot.input_rate + tokens[1] * slot.output_rate)
                if cost > job["reserve"]:
                    error = "reservation_exceeded"
                else:
                    plan = self._build(job, revision, response.text)
        except LLMError as exc:
            error, retry = "provider", exc.retryable
        except (TimeoutError, ConnectionError):
            error, retry = "transport", True
        except (ValueError, KeyError, TypeError, StopIteration):
            error = "invalid_candidate"
        except Exception:
            # Third-party providers may include credentials in exception text.
            error = "provider_exception"
        with self._transaction() as db:
            now = self.clock()
            current = db.execute("SELECT lease,due FROM jobs WHERE revision=? AND key=?",
                                 (revision, key)).fetchone()
            stale = current["lease"] != job["lease"] or current["due"] <= now
            db.execute("UPDATE revisions SET spent=spent+? WHERE revision=?",
                       (cost - job["reserve"], revision))
            self._event(db, revision, "provider", key=key, attempt=job["attempt"], cost=cost,
                        tokens=tokens, model=slot.provider.model, slot=slot.name, error=error,
                        stale=stale, elapsed_ms=round((time.monotonic() - started) * 1000))
            if error in ("usage_missing", "model_changed", "reservation_exceeded"):
                db.execute("""UPDATE jobs SET status='failed',error=?,lease=NULL WHERE revision=?
                              AND status IN ('running','queued','retryable')""", (error, revision))
                return True
            if stale:
                return True
            status, due = "done", 0
            if error:
                status = "failed"
                if retry and job["attempt"] < job["limit"]:
                    status, due = "retryable", now + 2 ** (job["attempt"] - 1)
            db.execute("""UPDATE jobs SET status=?,due=?,error=?,plan=?,lease=NULL
                          WHERE revision=? AND key=?""",
                       (status, due, error, _json(plan) if plan else None, revision, key))
            if not db.execute("SELECT 1 FROM jobs WHERE revision=? AND status!='done'", (revision,)).fetchone():
                db.execute("UPDATE revisions SET status='review' WHERE revision=?", (revision,))
                self._event(db, revision, "review")
        return True

    @staticmethod
    def _build(job, revision, text):
        speech = json.loads(text)["speech"]
        if not isinstance(speech, str) or not speech.strip() or len(speech) > 300 or "<" in speech:
            raise ValueError("invalid speech")
        result = scenes.generate_scene_plans(job["kp"], revision=revision)
        plan = next(p for p in result["plans"] if p["segment_id"] == job["segment"]["segment_id"])
        first = next(a for a in plan["scene"]["actions"] if a["type"] == "speech")
        first["text"] += " " + speech.strip()
        if scenes.validate_scene_plan(plan):
            raise ValueError("scene validation")
        return plan

    def _preview(self, db, revision):
        row = self._revision(db, revision)
        chapters = row["chapters"] = json.loads(row["chapters"])
        jobs = row["jobs"] = self._jobs(db, revision)
        plans = row["plans"] = []
        blockers = row["blockers"] = []
        groups = {}
        for j in jobs:
            j.pop("lease")
            raw = j.pop("plan")
            if not raw or j["status"] != "done":
                blockers.append([j["key"], j["error"] or j["status"]])
                continue
            plan = json.loads(raw)
            plans.append(plan)
            groups.setdefault((j["chapter"], j["kp"]), []).append(plan)
            j["export_sha256"] = _digest(plan)
            if (scenes.validate_scene_plan(plan) or plan["status"] != "validated"
                    or plan["segment_id"] != j["segment"] or plan["target"] != j["kp"]
                    or (not j["inherited"] and plan["revision"] != revision)):
                blockers.append([j["key"], "invalid_scene"])
        for chapter, inputs in chapters.items():
            for kp in inputs:
                group = groups.get((chapter, kp["target"]), [])
                expected = [s["segment_id"] for s in kp["segments"]]
                if (scenes.validate_kp_input(kp) or scenes.validate_playback_sequence(group)
                        or expected != [p["segment_id"] for p in group]):
                    blockers.append([chapter, kp["target"], "coverage"])
                    continue
                for segment, plan in zip(kp["segments"], group):
                    evidence = plan["evidence"]
                    if (evidence["relations"] != segment["relations"]
                            or evidence["sourceRefs"] != segment["sourceRefs"]
                            or evidence["prediction"] != segment["predictionPrompt"]
                            or plan["intent"] != segment["intent"]
                            or not plan["idempotency_key"].startswith(kp["source"]["sha256"] + ":")):
                        blockers.append([chapter, kp["target"], "source_or_relation"])
        events = row["events"] = [
            dict(at=e["at"], kind=e["kind"], **json.loads(e["detail"]))
            for e in db.execute("SELECT * FROM events WHERE revision=? ORDER BY rowid", (revision,))
        ]
        if not events or events[0].get("contract") != CONTRACT:
            blockers.append("contract")
        # Reconcile the ledger before review, publication and every live read.
        # Timed-out calls with no response retain their full reservation.
        reserved = {(e["key"], e["attempt"]): e["reserve"] for e in events if e["kind"] == "reserved"}
        settled = {(e["key"], e["attempt"]): e["cost"] for e in events if e["kind"] == "provider"}
        if (not settled.keys() <= reserved.keys()
                or sum(settled.get(k, amount) for k, amount in reserved.items()) != row["spent"]
                or any(j["status"] == "done" and not j["inherited"]
                       and (j["key"], j["attempt"]) not in settled for j in jobs)):
            blockers.append("cost_audit")
        if row["spent"] > row["budget"] or any(
            e.get("error") in ("usage_missing", "model_changed", "reservation_exceeded") for e in events
        ):
            blockers.append("cost_or_model")
        row["export_hash"] = _digest([chapters, plans])
        if row["status"] in ("published", "approved", "rolled_back") and (
            row["approved_hash"] != row["export_hash"] or not any(
                e["kind"] == "approved" and e["digest"] == row["export_hash"] for e in events
            )
        ):
            blockers.append("approval_missing")
        return row

    def preview(self, revision):
        with self._transaction() as db:
            return self._preview(db, revision)

    def review(self, revision, actor, comment, approve=True):
        if not actor.strip() or not comment.strip() or type(approve) is not bool:
            raise ValueError("reviewer, decision and review comments required")
        with self._transaction() as db:
            row = self._preview(db, revision)
            if row["status"] != "review" or (approve and row["blockers"]):
                raise ValueError("review blocked")
            decision = "approved" if approve else "rejected"
            db.execute("UPDATE revisions SET status=?,approved_hash=? WHERE revision=?",
                       (decision, row["export_hash"] if approve else None, revision))
            self._event(db, revision, decision, actor=actor, comment=comment, digest=row["export_hash"])

    @staticmethod
    def _current(db, book):
        row = db.execute("SELECT revision FROM live WHERE book=?", (book,)).fetchone()
        return row[0] if row else None

    def published(self, book):
        with self._transaction() as db:
            current = self._current(db, book)
            if not current:
                return None
            row = self._preview(db, current)
            if row["book"] != book or row["status"] != "published" or row["blockers"]:
                raise ValueError("invalid published revision")
            return row

    def publish(self, revision):
        with self._transaction() as db:
            row = self._preview(db, revision)
            book = row["book"]
            current = self._current(db, book)
            if db.execute("SELECT 1 FROM frozen_books WHERE book=?", (book,)).fetchone():
                raise ValueError("publication frozen")
            if row["blockers"]:
                raise ValueError("publication blocked")
            if current == revision and row["status"] == "published":
                return revision
            if row["status"] != "approved" or any(e["kind"] == "published" for e in row["events"]):
                raise ValueError("new approved revision required")
            if current:
                old = self._preview(db, current)
                if old["status"] != "published" or old["book"] != book or old["blockers"]:
                    raise ValueError("previous publication unavailable")
                db.execute("UPDATE revisions SET status='approved' WHERE revision=?", (current,))
            db.execute("UPDATE revisions SET status='published',previous=? WHERE revision=?", (current, revision))
            db.execute("INSERT OR REPLACE INTO live VALUES(?,?)", (book, revision))
            self._event(db, revision, "published", previous=current)
            return revision

    def rollback(self, book):
        with self._transaction() as db:
            return self._rollback(db, book)

    def _rollback(self, db, book):
        current = self._current(db, book)
        previous = self._revision(db, current)["previous"]
        row = self._preview(db, previous)
        if row["book"] != book or row["status"] != "approved" or row["blockers"]:
            raise ValueError("no safe previous publication")
        db.execute("UPDATE revisions SET status='rolled_back' WHERE revision=?", (current,))
        db.execute("UPDATE revisions SET status='published' WHERE revision=?", (previous,))
        db.execute("UPDATE live SET revision=? WHERE book=?", (previous, book))
        self._event(db, current, "rolled_back", restored=previous)
        self._event(db, previous, "restored", replaced=current)
        return previous


def main():
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="OpenMAIC 教师制作与审核。金额单位为微元。")
    parser.add_argument("db")
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit")
    submit.add_argument("book")
    submit.add_argument("chapters", type=Path, help="JSON 章节名到 KPInput 数组的映射")
    submit.add_argument("budget", type=int)
    for name in ("work", "preview", "cancel", "regenerate", "approve", "reject", "publish"):
        sub = commands.add_parser(name)
        sub.add_argument("revision", type=int)
        if name in ("approve", "reject"):
            sub.add_argument("actor")
            sub.add_argument("comment", help="确认教材保真、互动可操作性与教学意图，或说明驳回原因")
        if name == "regenerate":
            sub.add_argument("budget", type=int)
            sub.add_argument("keys", nargs="*", help="preview 中的 job key，默认全部未完成片段")
    for name in ("published", "rollback"):
        commands.add_parser(name).add_argument("book")
    args = parser.parse_args()
    queue = Authoring(args.db)
    command = args.command
    try:
        if command == "submit":
            result = queue.submit(args.book, json.loads(args.chapters.read_text(encoding="utf-8")), args.budget)
        elif command == "work":
            slot = Slot.configured()
            while queue.work(args.revision, slot):
                pass
            report = queue.preview(args.revision)
            result = {field: report[field] for field in ("revision", "status", "spent", "blockers", "jobs")}
        elif command in ("approve", "reject"):
            result = queue.review(args.revision, args.actor, args.comment, command == "approve")
        elif command == "regenerate":
            result = queue.regenerate(args.revision, args.keys or None, args.budget)
        elif command in ("published", "rollback"):
            result = getattr(queue, command)(args.book)
        else:
            result = getattr(queue, command)(args.revision)
        print(_json(result))
    except (ValueError, OSError, LLMError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
