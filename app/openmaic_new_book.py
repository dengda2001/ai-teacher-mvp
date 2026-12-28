"""Teacher-only, static New Book ingestion. Never render the raw snapshots as trusted HTML."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

from app import source_units as units

ROOT = Path(__file__).resolve().parents[1] / "data/source/new-book"
CONTRACT = f"{units.SCHEMA}:new-book-v1"
VERSION = "3"
KINDS = ("kp", "image", "formula", "experiment", "example", "practice", "solution")
# Explicit allowlist. Never discover a smaller baseline after an accidental deletion.
MANIFEST = (
    "1. vectors_and_scalars_ZDone.html",
    "2. speed_displacement_velocity.html",
    "3. acceleration_ZDone.html",
    "4. force_mass_momentum_ZDone.html",
    "5. density_pressure_gravity.html",
    "6. work_energy_power.html",
    "7.circular_motion.html",
    "8. elasticity_hookes_law.html",
    "Chem/chemical_equilibrium.html",
    "Heat.html",
    "Maths/1. real_numbers.html",
    "Maths/2. algebra_higher_level.html",
    "Maths/3. length_area_volume.html",
    "Maths/4. functions.html",
    "Maths/5_indices_and_logarithms_revised.html",
    "ch15+16_vibrations_and_sound.html",
    "ch17_wave_nature_of_light.html",
    "ch18_static_electricity.html",
    "ch19_potential_difference.html",
    "ch20_current_and_charge.html",
    "ch21_potential_difference_and_electromotive_force.html",
    "ch22_resistance.html",
    "ch23_heating_effect_of_an_electric_current.html",
    "ch24_semiconductors.html",
    "ch28_the_electron_corrected.html",
    "ch29_the_atom_the_nucleus_and_radioactivity.html",
    "ch30_fission_fusion_and_nuclear_energy.html",
    "ch31_particle_physics.html",
    "didnt check/Chem/allotropes_of_carbon_hydrocarbons.html",
    "didnt check/Chem/more_families_of_organic_compounds.html",
    "didnt check/Chem/reactions_of_organic_compounds.html",
    "didnt check/Maths/1. real_numbers.html",
    "didnt check/Maths/10. probability_and_statistics.html",
    "didnt check/Maths/11. geometry.html",
    "didnt check/Maths/12. trigonometry.html",
    "didnt check/Maths/13. coordinate_geometry_line.html",
    "didnt check/Maths/14. coordinate_geometry_circle.html",
    "didnt check/Maths/15. complex_numbers.html",
    "didnt check/Maths/16. construction_and_enlargement.html",
    "didnt check/Maths/17. proof_by_induction.html",
    "didnt check/Maths/6. sequences_and_number_patterns.html",
    "didnt check/Maths/7. financial_maths.html",
    "didnt check/Maths/8. differential_calculus.html",
    "didnt check/Maths/9. integral_calculus.html",
    "didnt check/Physics/ch25_magnets_and_magnetic_fields.html",
    "didnt check/Physics/ch26_current_in_a_magnetic_field.html",
    "didnt check/Physics/ch27_electromagnetic_induction.html",
    "xxxx. lenses.html",
    "xxxx. reflection_refraction.html",
)
PREVIEW = frozenset(path for path in MANIFEST if path.startswith("didnt check/"))


def _preview(path):
    return path in PREVIEW or "didnt check" in Path(path).parts


def _sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class _SourceDOM(units._Dom):
    """Extend the shared parser with lossless character spans, including embedded images."""

    def __init__(self, html):
        super().__init__()
        self.html = html
        self.lines = [0] + [m.end() for m in re.finditer("\n", html)]
        self.ends = {}
        self.feed(html)
        self.close()
        units._index_nodes(self.root)

    def node_offset(self, node):
        return self.lines[node.line - 1] + node.column - 1

    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1]
        super().handle_starttag(tag, attrs)
        if tag in units.VOID:
            node = parent.children[-1]
            self.ends[node] = self.node_offset(node) + len(self.get_starttag_text())

    def handle_startendtag(self, tag, attrs):
        super().handle_startendtag(tag, attrs)
        node = self.stack[-1].children[-1]
        self.ends[node] = self.node_offset(node) + len(self.get_starttag_text())

    def handle_endtag(self, tag):
        line, column = self.getpos()
        for node in reversed(self.stack[1:]):
            if node.tag == tag:
                self.ends[node] = self.html.index(">", self.lines[line - 1] + column) + 1
                break
        super().handle_endtag(tag)


_FORMULAS = {
    "equation", "formula", "math", "math-inline", "inline-math", "math-line", "eq-line",
    "inline-formula", "formula-item", "formula-row", "fraction", "live-equation",
}
_PRACTICE = units.QUESTION_CLASSES | units.QUESTION_DIV_CLASSES | {
    "exam-card", "practice-card", "lens-formula-question", "experiment-question",
    "original-part", "original-subquestion", "student-practice", "paper-task",
}


def _kind(node, ancestors):
    tag, classes = node.tag, node.class_set()
    if tag in {"img", "svg", "canvas", "image"}:
        return "image"
    if tag == "math" or classes & _FORMULAS:
        return "formula"
    if "solution" not in ancestors and (
        units._Builder._is_solution_container(node)
        or classes & {"answer", "final-answer", "answer-banner"}
    ):
        return "solution"
    if "experiment" in classes:
        return "experiment"
    if classes & units.EXAMPLE_CLASSES or units._Builder._is_example_container(node):
        return "example"
    if (classes & _PRACTICE or (tag in {"article", "fieldset"} and "question" in classes)
            or (not {"practice", "example"} & ancestors.keys()
                and any(child.has_cls("solution") for child in node.children))):
        return "practice"
    if tag == "section" or (tag in {"article", "div"} and "section" in classes):
        return "kp"
    return None


def _references(nodes, content):
    ids = Counter(n.get("id") for n in nodes if n.get("id"))
    errors = [f"duplicate_id:{key}" for key, n in ids.items() if n > 1]
    for node in nodes:
        refs = []
        for attr in ("aria-labelledby", "aria-describedby", "aria-controls", "for"):
            refs.extend(node.attrs.get(attr, "").split())
        for attr in ("href", "xlink:href"):
            href = node.attrs.get(attr, "")
            if href.startswith("#") and len(href) > 1:
                refs.append(unquote(href[1:]))
        for attr in ("fill", "stroke", "marker-end", "marker-start", "clip-path", "style"):
            refs.extend(re.findall(r"url\(#([^)]*)\)", node.attrs.get(attr, "")))
        errors.extend(f"broken_ref:{node.order}:{ref}" for ref in refs if ref not in ids)
        if node in content and node.tag in {"img", "image"}:
            src = node.get("src") or node.get("href") or node.get("xlink:href") or ""
            # This library is self-contained. Never resolve mutable assets over the network.
            if not (src.startswith("data:image/") and src.partition(",")[2].strip()):
                errors.append(f"unbound_image:{node.order}")
    return errors


def _teacher_only(node):
    while node:
        if (units._Builder._is_solution_container(node)
                or node.class_set() & {"answer", "final-answer", "answer-banner", "teacher-note",
                                       "teacher-notes", "teacher-warning", "hint"}):
            return True
        node = node.parent
    return False


def _extract(dom, inventory, path, sha256):
    items = []
    for node, kind, parent, target in inventory:
        if node not in dom.ends:
            continue
        start, end = dom.node_offset(node), dom.ends[node]
        items.append(dict(kind=kind, anchor=node.path, target=target, parent=parent,
                          teacher_only=_teacher_only(node),
                          order=node.order, start=start, end=end, path=path, sha256=sha256,
                          content_sha256=_sha(dom.html[start:end]), text=units.inline_text(node)))
    return items


def _counts(kinds):
    counts = Counter(kinds)
    return {k: counts[k] for k in KINDS}


def parse_source(path, html):
    dom = _SourceDOM(html)
    sha256 = _sha(html)
    nodes = list(units._iter_descendants(dom.root))
    root = units._Builder._content_root(dom.root)
    errors = _references(nodes, set(units._iter_descendants(root)))
    inventory = []

    def visit(node, parents, target):
        kind = _kind(node, parents)
        if kind:
            if kind == "kp":
                target = node.get("id") or node.path
            inventory.append((node, kind, next(reversed(parents.values()), None), target))
            parents = {**parents}
            parents.pop(kind, None)
            parents[kind] = node.path
        for child in node.children:
            if child.tag != "#text":
                visit(child, parents, target)

    visit(root, {}, None)
    items = _extract(dom, inventory, path, sha256)
    counts = _counts(kind for _, kind, _, _ in inventory)
    actual = _counts(i["kind"] for i in items)
    if not counts["kp"]:
        errors.append("missing_kp")
    expected = [(kind, n.path, n.order, parent, target) for n, kind, parent, target in inventory]
    observed = [(i["kind"], i["anchor"], i["order"], i["parent"], i["target"]) for i in items]
    by_anchor = {node.path: node for node, *_ in inventory}
    for item in items:
        node = by_anchor.get(item["anchor"])
        if (not node or item["path"] != path or item["sha256"] != sha256
                or item["start"] != dom.node_offset(node) or item["end"] != dom.ends.get(node)
                or item["content_sha256"] != _sha(html[item["start"]:item["end"]])):
            errors.append(f"source_mismatch:{item['order']}")
    if expected != observed:
        errors.append("order_or_anchor_drift")
    present = set(observed)
    omissions = {k: [row[1] for row in expected if row[0] == k and row not in present] for k in KINDS}
    diffs = {k: actual[k] - counts[k] for k in KINDS}
    if any(diffs.values()):
        errors.append("count_drift")
    # Teacher notes can sit outside main. Keep their exact spans separately from solutions.
    notes = [dict(anchor=n.path, start=dom.node_offset(n), end=dom.ends.get(n), path=path, sha256=sha256)
             for n in nodes if n.class_set() & {"teacher-note", "teacher-notes", "teacher-warning"}]
    if any(n["end"] is None for n in notes):
        errors.append("unclosed_teacher_note")
    report = dict(counts=counts, extracted=actual, omissions=omissions, diffs=diffs, blockers=errors,
                  teacher_notes=notes)
    return items, report


class NewBook:
    """One immutable snapshot per file fingerprint. Only the teacher-side pointers move."""

    def __init__(self, db: Path, root: Path = ROOT):
        self.db = db
        self.root = root.resolve()
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS sources(
                    revision TEXT PRIMARY KEY, path TEXT NOT NULL, sha256 TEXT NOT NULL,
                    html TEXT NOT NULL, items TEXT NOT NULL, report TEXT NOT NULL, checksum TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reviews(
                    revision TEXT PRIMARY KEY, reviewer TEXT NOT NULL, reviewed_at TEXT DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS pointers(
                    path TEXT PRIMARY KEY, approved TEXT, published TEXT
                );
            """)

    @staticmethod
    def _revision(path, sha256):
        return _sha(_json([path, sha256, CONTRACT, VERSION]))

    def _read(self, path):
        file = (self.root / path).resolve()
        if not file.is_relative_to(self.root):
            raise ValueError("path_escape")
        return file.read_bytes().decode("utf-8")

    @staticmethod
    def _snapshot(conn, revision):
        row = conn.execute("SELECT * FROM sources WHERE revision=?", (revision,)).fetchone()
        if row is None:
            return None
        _, path, sha256, html, items, report, checksum = row
        if _sha(html) != sha256 or _sha(_json([revision, path, sha256, items, report])) != checksum:
            raise ValueError("snapshot_corrupt")
        return dict(revision=revision, path=path, sha256=sha256, html=html,
                    items=json.loads(items), report=json.loads(report))

    def _sync_one(self, conn, path):
        html = self._read(path)
        sha256 = _sha(html)
        revision = self._revision(path, sha256)
        cached = self._snapshot(conn, revision)
        if cached:
            items, report = cached["items"], cached["report"]
        else:
            items, report = parse_source(path, html)
            encoded, audit = _json(items), _json(report)
            checksum = _sha(_json([revision, path, sha256, encoded, audit]))
            conn.execute("INSERT INTO sources VALUES (?,?,?,?,?,?,?)",
                         (revision, path, sha256, html, encoded, audit, checksum))
        approved, published = self._pointers(conn, path)
        previous = self._snapshot(conn, approved) if approved else None
        if previous:
            old = previous["report"]["counts"]
            report["approved_diff"] = {k: report["counts"][k] - old[k] for k in KINDS}
            if any(report["approved_diff"].values()):
                report["blockers"].append("approved_count_drift")
            def sequence(rows):
                return [(i["kind"], i["anchor"], i["target"]) for i in rows]
            if sequence(items) != sequence(previous["items"]):
                report["blockers"].append("approved_order_drift")
            for k in KINDS:
                before = [i["content_sha256"] for i in previous["items"] if i["kind"] == k]
                after = [i["content_sha256"] for i in items if i["kind"] == k]
                if before != after and Counter(before) == Counter(after):
                    report["blockers"].append(f"approved_order_drift:{k}")
        return dict(path=path, sha256=sha256, revision=revision, cache_hit=bool(cached),
                    preview_only=_preview(path), approved=approved, published=published, **report)

    @staticmethod
    def _pointers(conn, path):
        return conn.execute("SELECT approved,published FROM pointers WHERE path=?", (path,)).fetchone() or (None, None)

    def _paths(self, conn):
        # Baseline, prior snapshots (including deleted additions), and new HTML.
        known = {row[0] for row in conn.execute("SELECT DISTINCT path FROM sources")}
        current = {p.relative_to(self.root).as_posix() for p in self.root.rglob("*")
                   if p.suffix.lower() == ".html" and p.is_file()}
        return (*MANIFEST, *sorted((known | current) - set(MANIFEST)))

    def _missing(self, conn):
        return [p for p in self._paths(conn) if not (self.root / p).is_file()
                or not (self.root / p).resolve().is_relative_to(self.root)]

    def sync(self):
        files = []
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            for path in self._paths(conn):
                try:
                    entry = self._sync_one(conn, path)
                except (OSError, ValueError, RecursionError) as exc:
                    approved, published = self._pointers(conn, path)
                    reason = "missing_source" if isinstance(exc, OSError) else "invalid_source_or_cache"
                    entry = dict(path=path, preview_only=_preview(path), cache_hit=False,
                                 counts=_counts([]), extracted=_counts([]), diffs=_counts([]),
                                 omissions={k: [] for k in KINDS}, blockers=[reason],
                                 approved=approved, published=published)
                entry["baseline"] = path in MANIFEST
                files.append(entry)
        hits = sum(f["cache_hit"] for f in files)
        return dict(contract=CONTRACT, version=VERSION, files=files, total=len(files),
                    preview_only=sum(f["preview_only"] for f in files),
                    hits=hits, misses=len(files) - hits, blocked=sum(bool(f["blockers"]) for f in files),
                    counts={k: sum(f["counts"][k] for f in files) for k in KINDS})

    def _check(self, conn, revision):
        source = self._snapshot(conn, revision)
        if not source or source["path"] not in self._paths(conn):
            raise ValueError("unknown_revision")
        path = source["path"]
        if _preview(path):
            raise ValueError("preview_only")
        if self._missing(conn):
            raise ValueError("missing_source")
        entry = self._sync_one(conn, path)
        if entry["revision"] != revision:
            raise ValueError("stale_revision")
        if entry["blockers"]:
            raise ValueError("blocked:" + ",".join(entry["blockers"]))
        return path

    def approve(self, revision, reviewer):
        if not reviewer or not reviewer.strip():
            raise ValueError("teacher_review_required")
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            path = self._check(conn, revision)
            conn.execute("INSERT OR IGNORE INTO reviews(revision, reviewer) VALUES (?,?)",
                         (revision, reviewer.strip()))
            conn.execute("""INSERT INTO pointers(path, approved) VALUES (?,?)
                            ON CONFLICT(path) DO UPDATE SET approved=excluded.approved""", (path, revision))

    def publish(self, revision):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            path = self._check(conn, revision)
            if self._pointers(conn, path)[0] != revision:
                raise ValueError("teacher_review_required")
            conn.execute("UPDATE pointers SET published=? WHERE path=?", (revision, path))

    def approved(self, path, *, published=False):
        """Return a detached teacher snapshot, including answers. Never expose directly to students."""
        with closing(sqlite3.connect(self.db)) as conn:
            revision = self._pointers(conn, path)[int(published)]
            if _preview(path) or not conn.execute(
                "SELECT 1 FROM reviews WHERE revision=?", (revision,)
            ).fetchone():
                raise ValueError("teacher_review_required")
            source = self._snapshot(conn, revision)
            if not source or source["path"] != path or source["report"]["blockers"]:
                raise ValueError("invalid_snapshot")
            return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    report = NewBook(args.db).sync()
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(_json({k: v for k, v in report.items() if k != "files"}))


if __name__ == "__main__":
    main()
