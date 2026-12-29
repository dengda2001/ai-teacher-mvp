"""MAIC-12. Trusted backend only. MAIC-13 scopes released data to assignments."""
from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from difflib import SequenceMatcher

from app import source_units as units
from app.openmaic_classroom import map_formal_submit
from app.openmaic_conversion import Lessons, _private, _reading, _verified_nodes
from app.openmaic_new_book import NewBook, _SourceDOM, _json, _sha


def _link(key):
    return dict(path=key[0], target=key[1])


def _key(link):
    return link["path"], link["target"]


def _associate(path, target, refs, stem, catalog):
    home = (path, target)
    found = set()
    conflict = False
    for ref in refs:
        # A path may contain spaces. Unqualified identifiers prefer this chapter.
        chapter, sep, name = ref.rpartition("#")
        matches = {k for k in catalog if k[1] == name and (not chapter or k[0] == chapter)}
        if not sep and (path, name) in matches:
            matches = {(path, name)}
        conflict |= len(matches) != 1
        found.update(matches)
    # A collection section identifies a chapter of exercises, not a taught concept.
    collections = {"workbook", "exam", "exercises", "practice", "review", "questions"}
    if home in catalog and target.casefold() not in collections:
        conflict |= bool(found and home not in found)
        found.add(home)
    if found or conflict:
        status = "conflict" if conflict else "exact"
    else:
        words = re.findall(r"\w+", stem.casefold())
        for key in catalog:
            label = key[1].casefold()
            if label not in collections and len(label) >= 4 and any(SequenceMatcher(None, w, label).ratio() >= .8 for w in words):
                found.add(key)
        status = "fuzzy" if found else "unlinked"
    return status, [_link(k) for k in sorted(found)]


def _record(source, item, dom, node, catalog):
    def span(n):
        if n not in dom.ends:
            raise ValueError("unclosed_source")
        raw = dom.html[dom.node_offset(n):dom.ends[n]]
        return dict(anchor=n.path, html=raw, sha256=_sha(raw))

    def visible(n):
        if n.tag == "#text":
            return n.text
        if _private(n) or n.tag in units.SKIP_TAGS or n.tag in {
            "svg", "button", "option", "textarea", "select", "summary", "iframe", "object",
        }:
            return ""
        text = "".join(visible(c) for c in n.children)
        if n.tag in {"sup", "sub"}:
            return ("^" if n.tag == "sup" else "_") + "{" + text + "}"
        return text + (" " if n.tag in units.BLOCK_TAGS else "")

    question = span(node)
    if question["sha256"] != item["content_sha256"]:
        raise ValueError("source_drift")
    answers, explanations, combined = [], [], []
    fields, optional_controls = [], set()
    for child in units._iter_descendants(node):
        classes = child.class_set()
        if child.tag == "input" and "data-expected" in child.attrs:
            # Only expose response order and keyboard type. No source attributes.
            fields.append(dict(index=len(fields), mode="decimal" if child.get("inputmode") == "decimal" else "text"))
        if (child.tag == "button" and "explore-preset" in classes
                and child.get("data-preset") in {"workbookCone", "tank", "frustum", "cylinderSphere"}):
            optional_controls.add(child.path)
        if (classes & {"answer", "final-answer", "answer-banner", "correct-answer"}
                or "data-expected" in child.attrs):
            answers.append(span(child))
        elif classes & {"explanation", "rationale", "worked-step"}:
            explanations.append(span(child))
        elif units._Builder._is_solution_container(child):
            combined.append(span(child))
    # Some books give only one worked solution. Keep that exact shared span.
    stem = " ".join(visible(node).split())
    refs = [s.strip() for s in node.get("data-kp", "").split(",") if s.strip()]
    # The complete figure/formula projection is the reviewed reader document.
    # Plain text is only a search aid. Never downgrade a lost control to text.
    document, _, _, _, _, unsupported = _reading(source, node, {}, False)
    if any(c["tag"] in {"button", "select", "iframe", "audio", "video", "input"}
           and c["anchor"] not in optional_controls for c in unsupported):
        raise ValueError("unsupported_question_control")
    status, links = _associate(source["path"], item["target"], refs, stem, catalog)
    if optional_controls and status == "exact":
        status = "review"
    return dict(id=_sha(_json([source["revision"], item["anchor"]])), path=source["path"],
                target=item["target"], source_revision=source["revision"], question=question,
                answers=answers or combined, explanations=explanations or combined, stem=stem,
                status=status, links=links, document=document, omitted_controls=sorted(optional_controls),
                fields=fields or [dict(index=0, mode="text")])


class Questions:
    """One repository per trusted teacher identity. Actor comes from server auth."""

    def __init__(self, book: NewBook, teacher_id: str):
        if not isinstance(teacher_id, str) or not teacher_id.strip():
            raise ValueError("teacher_required")
        self.book = book
        self.teacher_id = teacher_id
        self.lessons = Lessons(book)
        with closing(sqlite3.connect(book.db)) as conn, conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS question_releases(
                revision TEXT PRIMARY KEY, teacher TEXT NOT NULL, payload TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")

    def _authorize(self, actor):
        if actor != self.teacher_id:
            raise PermissionError("teacher_required")

    def draft(self, paths, *, actor, targets=None):
        self._authorize(actor)
        sources = {path: self.book.approved(path) for path in sorted(set(paths))}
        catalog = {(path, i["target"]) for path, s in sources.items() for i in s["items"]
                   if i["kind"] == "kp" and not i["teacher_only"]}
        selected = catalog if targets is None else {tuple(k) for k in targets}
        if not selected or not selected <= catalog or {p for p, _ in selected} != set(sources):
            raise ValueError("invalid_targets")
        rows = []
        for path, source in sources.items():
            _verified_nodes(source)
            dom = _SourceDOM(source["html"])
            nodes = {n.path: n for n in units._iter_descendants(dom.root)}
            for item in source["items"]:
                if item["kind"] != "practice" or item["teacher_only"]:
                    continue
                if item["target"] and (path, item["target"]) not in selected:
                    continue
                node = nodes[item["anchor"]]
                parent = node
                while parent and not _private(parent):
                    parent = parent.parent
                if parent is None:
                    rows.append(_record(source, item, dom, node, catalog))
        return dict(paths=list(sources), targets=[list(k) for k in sorted(selected)],
                    sources={p: s["revision"] for p, s in sources.items()}, questions=rows,
                    review=[q["id"] for q in rows if q["status"] != "exact"],
                    previous=self._head())

    def _head(self):
        with closing(sqlite3.connect(self.book.db)) as conn:
            row = conn.execute("""SELECT revision FROM question_releases WHERE teacher=?
                                  ORDER BY rowid DESC LIMIT 1""", (self.teacher_id,)).fetchone()
            return row[0] if row else None

    def _load(self, revision):
        with closing(sqlite3.connect(self.book.db)) as conn:
            row = conn.execute("SELECT payload FROM question_releases WHERE revision=? AND teacher=?",
                               (revision, self.teacher_id)).fetchone()
        if not row or _sha(row[0]) != revision:
            raise ValueError("invalid_release")
        return json.loads(row[0])

    def released(self, revision):
        data = self._load(revision)
        return dict(revision=revision, lessons=data["lessons"], questions=[
            dict(id=q["id"], stem=q["stem"], document=q["document"], links=q["links"],
                 fields=q["fields"]) for q in data["questions"]
        ])

    def live(self):
        with closing(sqlite3.connect(self.book.db)) as conn:
            for (revision,) in conn.execute("""SELECT revision FROM question_releases
                    WHERE teacher=? ORDER BY rowid DESC""", (self.teacher_id,)):
                try:
                    return self.released(revision)
                except ValueError:
                    continue
        raise ValueError("release_required")

    def publish(self, draft, *, actor, resolutions=None):
        self._authorize(actor)
        expected = self.draft(draft["paths"], targets=draft["targets"], actor=actor)
        if _json(expected) != _json(draft):
            raise ValueError("question_drift")
        resolutions = {} if resolutions is None else resolutions
        if set(resolutions) != set(expected["review"]):
            raise ValueError("review_required")
        selected = {tuple(k) for k in expected["targets"]}
        questions = expected["questions"]
        for q in questions:
            if not q["stem"] or not q["answers"]:
                raise ValueError("incomplete_source")
            if q["id"] in resolutions:
                q["links"] = resolutions[q["id"]]
            if not q["links"] or any(link not in [_link(k) for k in selected] for link in q["links"]):
                raise ValueError("invalid_link")
        lessons = []
        for path, target in sorted(selected):
            lesson = self.lessons.approved(path, target)
            if lesson["source_revision"] != expected["sources"][path]:
                raise ValueError("lesson_drift")
            lessons.append({k: lesson[k] for k in ("path", "target", "revision", "source_revision", "plans")})
        previous = expected["previous"]
        if previous:
            old = self._load(self.live()["revision"])
            lessons.extend(l for l in old["lessons"] if _key(l) not in selected)
            for q in old["questions"]:
                if _key(q) in selected or (not q["target"] and q["path"] in expected["paths"]):
                    continue
                if any(_key(link) in selected for link in q["links"]):
                    raise ValueError("linked_revision_required")
                questions.append(q)
        payload = _json(dict(teacher=actor, previous=previous, lessons=lessons, questions=questions))
        revision = _sha(payload)
        with closing(sqlite3.connect(self.book.db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if self._head() != previous:
                raise ValueError("stale_revision")
            for lesson in lessons:
                path, target = _key(lesson)
                if (path, target) in selected and (
                    self.book._pointers(conn, path)[0] != lesson["source_revision"]
                    or self.lessons._head(conn, path, target) != lesson["revision"]
                ):
                    raise ValueError("stale_revision")
            conn.execute("INSERT INTO question_releases(revision, teacher, payload) VALUES (?,?,?)",
                         (revision, actor, payload))
        return revision

    def rollback(self, revision, *, actor):
        self._authorize(actor)
        with closing(sqlite3.connect(self.book.db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if revision != self._head():
                raise ValueError("stale_revision")
            current = self._load(revision)
            previous = self._load(current["previous"])
            previous.update(previous=revision, rollback_of=revision)
            payload = _json(previous)
            restored = _sha(payload)
            conn.execute("INSERT INTO question_releases(revision, teacher, payload) VALUES (?,?,?)",
                         (restored, actor, payload))
            return restored

    def formal_submit(self, revision, path, payload, snapshot, binding, *, action_id):
        """Map the authorized assignment's active prompt to a backend /turn action only."""
        if revision != self.live()["revision"]:
            raise ValueError("stale_revision")
        link = _link((path, payload.get("kpId")))
        if not any(q["id"] == payload.get("questionVersionId") and link in q["links"]
                   for q in self.released(revision)["questions"]):
            raise ValueError("unreleased_question")
        return map_formal_submit(payload, snapshot, binding, action_id=action_id)["action"]
