"""Build an isolated, teacher-only review snapshot from HTML and ai-teacher-extract."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path

from app import bank_chem, bank_maths
from app.bank_classify import add_review_annotations, suggest_skills
from app.bank_examples import extract_examples
from app.bank_links import section_for, source_locations, teaching_constraints, visual_links
from app.bank_media import audit_media
from app.bank_numeric import audit_numeric
from app.bank_parts import propose_parts
from app.bank_review import write_review
from app.bank_rubric import propose_rubric
from app.ch23_source import CHAPTER_CODE, SRC, Dom, Node, find_all, norm, raw_inline
from infra.item_rules import rules


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def inventory(root: Path):
    """Prefer the main copy over identical unchecked material."""
    files = sorted(root.rglob("*.html"), key=lambda f: ("didnt check" in f.parts, f))
    seen = {}
    for f in files:
        if not f.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Source escapes textbook root: {f.name}")
        path = f.relative_to(root)
        subject = next((s for s in ("Chem", "Maths") if s in path.parts), "Physics")
        digest = hashlib.sha256(f.read_bytes()).hexdigest()
        name = path.as_posix()
        yield dict(path=name, subject=subject, sha256=digest,
                   unchecked="didnt check" in path.parts,
                   canonical=seen.setdefault((subject, digest), name))


def physics_candidates(root: Node):
    """Keep only direct solution pairs. Positions refer to the hashed source revision."""
    for index, card in enumerate(find_all(root), 1):
        if card.has_cls("worked-example") or not (
            card.tag == "article" or set(card.cls().split()).intersection({
                "practice-question", "question-part", "original-part",
                "original-subquestion", "experiment-question", "student-practice",
            })
        ):
            continue
        solutions = [n for n in card.children if n.has_cls("solution")]
        if len(solutions) != 1:
            continue
        solution = solutions[0]
        stem = card.children[:card.children.index(solution)]
        yield dict(anchor=f"element-{index}", kind="unclassified",
                   question=norm(" ".join(plain(n) for n in stem)),
                   answer=norm(" ".join(plain(n) for n in solution.children)))


def plain(n: Node) -> str:
    if n.tag in ("script", "style", "summary", "details", "button", "textarea"):
        return ""
    if n.tag in ("svg", "img", "canvas"):
        return "[diagram]"
    if n.tag in ("#text", "sup", "sub"):
        return raw_inline(n)
    return "".join(plain(child) for child in n.children) + (
        " " if n.tag in ("p", "div", "li", "td", "br", "h3", "h4") else ""
    )


def review_flags(q, spec, chapter_id):
    flags = []
    stem = q.get("question") or ""
    if not stem.strip():
        flags.append("missing_stem")
    if not (q.get("answer") or "").strip():
        flags.append("missing_answer")
    if not spec:
        flags.append("no_extracted_spec")
    if re.search(r"\b(draw|sketch|plot|construct)\b", stem, re.I):
        flags.append("drawing")
    if q["kind"] == "numeric" and re.search(
        r"\b(explain|describe|state|justify|give two reasons|why|prove)\b", stem, re.I
    ):
        flags.append("check_written_part")
    if q.get("sub_parts", 0) > 1 or q["kind"] == "mixed":
        flags.append("check_subparts")
    if "[diagram]" in stem:
        flags.append("check_diagram")
    return flags


def seed_fields(q, chapter_id):
    if not q.get("knowledge_point_id"):
        return []
    number = str(q.get("qnum", ""))
    if not number.isdecimal():
        return []
    anchor = q["knowledge_point_id"].split("#")[-1]
    rule = rules("practice").get(f"{chapter_id}:{anchor}:{int(number)}")
    return rule["answer_spec"]["fields"] if rule and rule["answer_type"] == 0 else []


def store_examples(db, cid, examples, sections, locations, visuals):
    for ex in examples:
        key = ex.get("id") or f"{cid}:supplement:{ex['anchor']}"
        if ex.get("chapter_id", cid) != cid:
            raise ValueError(f"Cross-chapter example: {key}")
        section, skill = section_for(ex, locations, sections)
        media = visuals.get(key, []) + ex.get("visuals", [])
        db.execute("""INSERT INTO worked_example
            (id,chapter_id,origin,section_id,skill_id,stem,answer,media,payload)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (key, cid, "export" if ex.get("id") else "supplement", section, skill,
             ex["question"], ex["answer"], encode(media), encode(ex)))


def stage(db, root, export, annotations=None, *, galleries=None):
    """Staging only. No student, credit, session or live item tables."""
    db.executescript("""
        CREATE TABLE chapter (
            id TEXT PRIMARY KEY, subject TEXT, path TEXT UNIQUE, sha256 TEXT,
            flags TEXT, content TEXT
        );
        CREATE TABLE skill (
            id TEXT PRIMARY KEY, chapter_id TEXT REFERENCES chapter(id),
            anchor TEXT, title TEXT
        );
        CREATE TABLE worked_example (
            id TEXT PRIMARY KEY, chapter_id TEXT REFERENCES chapter(id),
            origin TEXT, section_id TEXT REFERENCES skill(id), skill_id TEXT REFERENCES skill(id),
            stem TEXT, answer TEXT, media TEXT, payload TEXT,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status='pending')
        );
        CREATE TABLE candidate (
            id TEXT PRIMARY KEY, chapter_id TEXT REFERENCES chapter(id),
            origin TEXT, locator TEXT, kind TEXT, stem TEXT, answer TEXT,
            payload TEXT, extracted_spec TEXT, flags TEXT,
            section_id TEXT REFERENCES skill(id), skill_id TEXT REFERENCES skill(id),
            media TEXT, numeric_audit TEXT, teaching TEXT,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status='pending')
        );
        CREATE TABLE proposed_part (
            candidate_id TEXT REFERENCES candidate(id), ordinal INTEGER, kind TEXT,
            prompt TEXT, rubric TEXT, reference TEXT,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status='pending'),
            PRIMARY KEY(candidate_id, ordinal)
        );
        CREATE TABLE skill_suggestion (
            candidate_id TEXT REFERENCES candidate(id), skill_id TEXT REFERENCES skill(id),
            reason TEXT NOT NULL, score REAL CHECK(score BETWEEN 0 AND 1),
            method TEXT NOT NULL CHECK(method IN ('rule','agent')),
            PRIMARY KEY(candidate_id, skill_id)
        );
        CREATE TABLE rubric_suggestion (
            candidate_id TEXT, ordinal INTEGER, method TEXT NOT NULL,
            criterion TEXT NOT NULL, evidence TEXT NOT NULL,
            FOREIGN KEY(candidate_id, ordinal) REFERENCES proposed_part(candidate_id, ordinal)
        );
        CREATE INDEX rubric_by_item ON rubric_suggestion(candidate_id,ordinal);
        CREATE INDEX by_chapter ON candidate(chapter_id);
        CREATE INDEX examples_by_chapter ON worked_example(chapter_id);
        CREATE VIEW skill_coverage AS
            SELECT s.*,
              (SELECT COUNT(*) FROM worked_example e WHERE e.skill_id=s.id) AS examples,
              (SELECT COUNT(*) FROM candidate q WHERE q.skill_id=s.id) AS practices
            FROM skill s;
    """)
    rows = [json.loads(line) for line in (export / "corpus.jsonl").read_text().splitlines()]
    by_path = {r["chapter"]["rel_path"]: r for r in rows}
    if len(by_path) != len(rows):
        raise ValueError("Duplicate chapter path in export")
    with closing(sqlite3.connect((export / "corpus.sqlite").resolve().as_uri()+"?mode=ro",
                                 uri=True)) as source:
        source.row_factory = sqlite3.Row
        specs = {r["question_id"]: dict(r) for r in source.execute("SELECT * FROM answer_spec")}
    files = list(inventory(root))
    if not files:
        raise ValueError("No HTML files found")
    report = dict(files=files, chapters=[], missing_sources=sorted(
        by_path.keys() - {r["path"] for r in files}
    ))
    numbers = set()
    for f in files:
        path = f["path"]
        match = re.match(r"(?:ch)?(\d+(?:\+\d+)*)(?:[._ ])", Path(path).name)
        if f["subject"] == "Physics":
            f["numbers"] = list(map(int, match[1].split("+"))) if match else []
            numbers.update(f["numbers"])
        row = by_path.get(path)
        html = (root / path).read_text(encoding="utf-8")
        gallery = [] if galleries is not None and row and path == f["canonical"] else None
        media_audit = audit_media(root, root / path, html, export, row or {}, gallery)
        if gallery is not None:
            galleries[path] = gallery
            media_audit["static_previews"] = sum(bool(uri) for _, _, uri in gallery)
            media_audit["original_only"] = len(gallery) - media_audit["static_previews"]
        f["media_counts"] = media_audit["source"]
        if path != f["canonical"]:
            continue
        if row is None:
            f["missing_export"] = True
            continue
        cid = row["chapter"]["id"]
        dom = Dom()
        dom.feed(html)
        dom.close()
        issues = ["unchecked_source"] if f["unchecked"] else []
        if cid == CHAPTER_CODE and hashlib.sha256(SRC.read_bytes()).hexdigest() != f["sha256"]:
            issues.append("source_revision_mismatch")
        worked = len(find_all(dom.root, cls="worked-example"))
        examples = row["examples"] or (extract_examples(dom.root) if worked else [])
        if worked > len(examples):
            issues.append("check_worked_examples")
        issues.extend(media_audit["issues"])
        questions = row["questions"]
        origin = "export"
        if not questions:
            issues.append("empty_export")
            origin = "supplement"
            if f["subject"] == "Maths":
                questions = bank_maths.extract_candidates(html)
            elif f["subject"] == "Chem" and Path(path).name == "chemical_equilibrium.html":
                questions = bank_chem.extract_candidates(html)
            elif f["subject"] == "Physics":
                questions = list(physics_candidates(dom.root))
        if not questions:
            issues.append("no_candidates")
        # Keep nested formula-practice groups, including those outside exported sections.
        # Preserve their source anchors explicitly as unreviewed section suggestions.
        points = list(row["knowledge_points"])
        for node in find_all(dom.root, cls="formula-practice"):
            anchor = node.get("id")
            if anchor and not any(k["anchor"] == anchor for k in points):
                points.append(dict(id=f"{cid}#{anchor}", anchor=anchor, title=anchor,
                                   origin="supplement", chapter_id=cid))
        content = {k: v for k, v in row.items() if k not in ("questions", "scripts")}
        content["media_audit"] = media_audit
        content["knowledge_points"] = points
        db.execute("INSERT INTO chapter VALUES (?,?,?,?,?,?)",
                   (cid, f["subject"], path, f["sha256"], encode(issues), encode(content)))
        sections = {kp["id"]: kp["anchor"] for kp in points}
        db.executemany("INSERT INTO skill VALUES (?,?,?,?)", [
            (kp["id"], cid, kp["anchor"], kp["title"]) for kp in points
        ])
        locations = source_locations(dom.root, points)
        visuals = visual_links(row["visuals"])
        store_examples(db, cid, examples, sections, locations, visuals)
        part_count = 0
        counts = Counter()
        for q in questions:
            if origin == "export":
                if q["chapter_id"] != cid or (
                    q.get("knowledge_point_id") and q["knowledge_point_id"] not in sections
                ):
                    raise ValueError(f"Cross-chapter reference: {q['id']}")
                key = q["id"]
                spec = specs.get(key)
                locator = q.get("qnum") or key
            else:
                key = f"{cid}:supplement:{q['anchor']}"
                spec = None
                locator = q["anchor"]
            flags = review_flags(q, spec, cid)
            section, skill = section_for(q, locations, sections)
            if not skill:
                flags.append("map_skill")
            media = visuals.get(key, [])
            if media:
                flags.append("verify_asset_rendering")
            numeric = audit_numeric(q, spec)
            flags.extend(numeric["flags"])
            fields = seed_fields(q, cid)
            if fields:
                numeric["seed"] = fields
                expected = [(f["value"], f["unit"]) for f in fields]
                if expected != [(v["value"], v["unit"]) for v in numeric["values"]]:
                    flags.append("compare_seed_spec")
            parts = propose_parts(q)
            if len(parts) > 1:
                part_count += 1
            counts.update(flags)
            db.execute("""INSERT INTO candidate
                (id,chapter_id,origin,locator,kind,stem,answer,payload,extracted_spec,flags,
                 section_id,skill_id,media,numeric_audit,teaching)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, cid, origin, locator, q["kind"], q["question"], q["answer"],
                 encode(q), encode(spec) if spec else None, encode(flags), section, skill,
                 encode(media), encode(numeric), encode(teaching_constraints(key))))
            db.executemany("""INSERT INTO proposed_part
                (candidate_id,ordinal,kind,prompt,rubric,reference) VALUES (?,?,?,?,?,?)""",
                [(key, i, part["kind"], part["prompt"], part["rubric"], part["reference"])
                 for i, part in enumerate(parts, 1)])
            criteria = propose_rubric(q, parts, numeric)
            db.executemany("INSERT INTO rubric_suggestion VALUES (?,?,?,?,?)", [
                (key, point["part"], point["method"], point["criterion"], point["evidence"])
                for point in criteria
            ])
        report["chapters"].append(dict(id=cid, subject=f["subject"], flags=issues,
            source_sections=len(points), media_audit=media_audit,
            original_examples=len(row["examples"]), examples=len(examples),
            split_candidates=part_count, visuals=len(row["visuals"]),
            original=len(row["questions"]), candidates=len(questions), review=dict(counts)))
    suggestions = suggest_skills(db)
    report["rule_suggestions"] = sum(bool(options) for options in suggestions.values())
    report["agent_suggestions"] = add_review_annotations(db, annotations or [], suggestions)
    db.executemany("INSERT INTO skill_suggestion VALUES (?,?,?,?,?)", [
        (key, item["skill_id"], item["reason"], item["score"], item.get("method", "rule"))
        for key, options in suggestions.items() for item in options
    ])
    report["proposed_skills"] = sum(bool(options) for options in suggestions.values())
    report["rubric_candidates"] = db.execute(
        "SELECT count(DISTINCT candidate_id) FROM rubric_suggestion"
    ).fetchone()[0]
    report["unmatched_physics_numbers"] = sorted(set(range(1, max(numbers, default=0)+1)) - numbers)
    return report


def build(root: Path, export: Path, output: Path, *, annotations=()):
    """Require a new snapshot directory to avoid overwriting previous review work."""
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".bank-") as tmp:
        staging = Path(tmp)
        with closing(sqlite3.connect(staging / "review.sqlite")) as db:
            db.execute("PRAGMA foreign_keys=ON")
            galleries = {}
            with db:
                report = stage(db, root, export, annotations, galleries=galleries)
            write_review(db, staging, books=root, galleries=galleries)
        (staging / "manifest.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True)+"\n", encoding="utf-8"
        )
        staging.rename(output)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("books", "export", "output"):
        parser.add_argument("--"+arg, required=True, type=Path)
    parser.add_argument("--annotations", type=Path, nargs="+", default=[],
                        help="Optional local draft classifications, validated against source text")
    args = parser.parse_args()
    notes = [row for path in args.annotations for row in json.loads(path.read_text(encoding="utf-8"))]
    result = build(args.books, args.export, args.output, annotations=notes)
    print(len(result["files"]), "files,", len(result["chapters"]), "chapters,",
          sum(c["candidates"] for c in result["chapters"]), "pending candidates")
