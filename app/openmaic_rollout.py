"""Operator controls in the MAIC-08 database. No public promotion endpoint."""
import json

from app.openmaic_authoring import Authoring, _digest, _json


class Rollout(Authoring):
    def __init__(self, path, slot):
        super().__init__(path)
        self.identity = _json([slot.name, slot.provider.model, slot.input_rate, slot.output_rate])
        with self._transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS cohorts(
                    book TEXT PRIMARY KEY, tenant TEXT, chapter TEXT, revision INTEGER,
                    internal TEXT, percent INTEGER, stopped INTEGER, UNIQUE(tenant,chapter));
                CREATE TABLE IF NOT EXISTS room_state(scope TEXT PRIMARY KEY, state TEXT);
                CREATE TABLE IF NOT EXISTS bridge_log(
                    revision INTEGER, at REAL, kind TEXT, result TEXT, latency_ms INTEGER);
            """)

    def internal(self, book, tenant, chapter, students, *, evidence):
        """Operator attestation references the external dual-course acceptance report."""
        if not evidence.strip() or not students or not chapter or not tenant:
            raise ValueError("missing evidence or cohort")
        with self._transaction() as db:
            rev = self._current(db, book)
            row = self._preview(db, rev)
            if (row["status"] != "published" or row["blockers"] or row["slot"] != self.identity
                    or row["book"] != book or list(row["chapters"]) != [chapter]):
                raise ValueError("publication blocked")
            db.execute("""INSERT INTO cohorts VALUES(?,?,?,?,?,0,0)
                ON CONFLICT(book) DO UPDATE SET revision=excluded.revision, internal=excluded.internal,
                    percent=0, stopped=0 WHERE tenant=excluded.tenant AND chapter=excluded.chapter
                    AND revision!=excluded.revision""",
                       (book, str(tenant), chapter, rev, _json(list(map(str, students)))))
            if db.execute("SELECT changes()").fetchone()[0] != 1:
                raise ValueError("cohort already bound")
            self._event(db, rev, "internal", evidence=evidence)

    def expand(self, book, *, evidence):
        with self._transaction() as db:
            cohort = db.execute("SELECT * FROM cohorts WHERE book=?", (book,)).fetchone()
            current = self._current(db, book)
            row = self._preview(db, current)
            if (not cohort or cohort["stopped"] or current != cohort["revision"] or row["blockers"]
                    or row["slot"] != self.identity or not evidence.strip() or cohort["percent"] == 100):
                raise ValueError("expansion blocked")
            window = row["events"][-1]["at"]
            if not db.execute("""SELECT 1 FROM bridge_log WHERE revision=? AND at>?
                    AND result='ok' AND kind='playback.action_executed'""", (current, window)).fetchone():
                raise ValueError("observation missing")
            if db.execute("""SELECT 1 FROM bridge_log WHERE revision=? AND at>?
                    AND result='runtime_error'""", (current, window)).fetchone():
                raise ValueError("runtime incident requires review")
            percent = 5 if cohort["percent"] == 0 else 100
            db.execute("UPDATE cohorts SET percent=? WHERE book=?", (percent, book))
            self._event(db, current, "expanded", percent=percent, evidence=evidence)

    def stop(self, book, reason, *, expected_revision):
        with self._transaction() as db:
            if self._current(db, book) != expected_revision:
                raise ValueError("publication changed")
            db.execute("INSERT OR REPLACE INTO frozen_books VALUES(?,?)", (book, expected_revision))
            db.execute("UPDATE cohorts SET stopped=1 WHERE book=?", (book,))
            self._event(db, expected_revision, "stopped", reason=reason)
            db.execute("INSERT INTO bridge_log VALUES(?,?,?,?,?)",
                       (expected_revision, self.clock(), "stop", reason, 0))
            previous = self._revision(db, expected_revision)["previous"]
            if previous:
                old = self._preview(db, previous)
                if old["book"] == book and old["status"] == "approved" and not old["blockers"]:
                    return self._rollback(db, book)
            return None

    def clear_freeze(self, book, *, expected_revision, evidence):
        """Allow a new reviewed release. The stopped cohort stays stopped."""
        with self._transaction() as db:
            if not evidence.strip() or not db.execute(
                "DELETE FROM frozen_books WHERE book=? AND revision=?", (book, expected_revision)
            ).rowcount:
                raise ValueError("freeze or remediation evidence missing")
            self._event(db, expected_revision, "freeze_cleared", evidence=evidence)

    def select(self, db, tenant, chapter, student):
        cohort = db.execute("SELECT * FROM cohorts WHERE tenant=? AND chapter=?", (tenant, chapter)).fetchone()
        if not cohort:
            return None
        book = cohort["book"]
        live = self._current(db, book)
        if cohort["stopped"]:
            if live != self._revision(db, cohort["revision"])["previous"]:
                return None
        elif live != cohort["revision"]:
            return None
        bucket = int(_digest([tenant, book, student])[:8], 16) % 100
        if student not in json.loads(cohort["internal"]) and bucket >= cohort["percent"]:
            return None
        row = self._preview(db, live)
        if (row["book"] != book or row["status"] != "published" or row["blockers"]
                or row["slot"] != self.identity or list(row["chapters"]) != [chapter]):
            raise Blocker(book, live, "invalid_publication")
        return row

    def report(self, revision):
        with self._transaction() as db:
            row = self._preview(db, revision)
            metrics = [dict(r) for r in db.execute("""SELECT kind,result,count(*) AS n,
                avg(latency_ms) AS mean_ms FROM bridge_log WHERE revision=? GROUP BY kind,result""",
                                                   (revision,))]
            total = sum(m["n"] for m in metrics)
            errors = sum(m["n"] for m in metrics if m["result"] != "ok")
            return dict(revision=revision, spent=row["spent"], jobs=len(row["jobs"]),
                        rejected=sum(e["kind"] == "rejected" for e in row["events"]),
                        error_rate=errors / total if total else None, metrics=metrics)


class Blocker(Exception):
    def __init__(self, book, revision, reason):
        self.book, self.revision, self.reason = book, revision, reason
