"""Read-only reconciliation of source questions, reviewed versions and submissions."""
from pathlib import Path

from app.import_review import _parse_provenance

ROOT = Path(__file__).resolve().parents[1]


def part_keys(spec):
    """Stable rubric keys. Do not infer subquestions from punctuation or marks."""
    return [str(p.get("id") or p.get("key")) for group in ("parts", "fields", "written")
            for p in (spec.get(group) or []) if isinstance(p, dict) and (p.get("id") or p.get("key"))]


def source_inventory(chapter, sha, points, questions, visuals):
    return dict(chapter_code=chapter.get("id") or chapter["code"], source=chapter["rel_path"],
                source_sha256=sha, targets=points, questions=questions, visuals=visuals)


def bank_inventory(bundle):
    plan, content = bundle["plan"], bundle["content"]
    questions = []
    for purpose, table in enumerate(("worked_example", "candidate")):
        for q in bundle[table]:
            loc = q.get("locator") or q["id"]
            spec = plan["practice"].get(loc, {}) if purpose else {}
            questions.append(dict(target=q["skill_id"] or q["section_id"], code=q["id"],
                                  purpose=purpose, locator=loc, parts=part_keys(spec)))
    return source_inventory(content["chapter"], plan["sha256"],
                            {p["id"]: p["anchor"] for p in content["knowledge_points"]},
                            questions, content["visuals"])


def coverage_report(db, inventory, *, student_id=None):
    """Count distinct source items, not attempts. Pending and retired may overlap (T10)."""
    code, sha = inventory["chapter_code"], inventory["source_sha256"]
    rows = db.execute(
        """SELECT i.code,k.code,i.status,v.status,v.is_current,v.gradeable,v.provenance,
                  v.answer_spec,v.id,EXISTS(SELECT 1 FROM answer a WHERE a.item_version_id=v.id
                    AND a.source=CASE i.purpose WHEN 1 THEN 0 ELSE 1 END AND (? IS NULL OR a.student_id=?))
           FROM chapter c JOIN knowledge_point k ON k.chapter_id=c.id
           JOIN item i ON i.knowledge_point_id=k.id JOIN item_version v ON v.item_id=i.id
           WHERE c.code=? ORDER BY v.is_current DESC,v.version DESC""", (student_id, student_id, code))
    versions = {}
    mismatches = set()
    for item, target, retired, status, current, gradeable, raw, spec, vid, answered in rows:
        review = _parse_provenance(raw).get("review") or {}
        if not isinstance(review, dict) or review.get("source_sha256") != sha:
            mismatches.add(item)
            continue
        versions.setdefault((target, item), (retired, status, current, gradeable, review, spec, vid, answered))
    targets = {}
    issues = []
    matched_versions = {}

    def counts():
        return dict(original=0, parsed=0, pending_review=0, retired=0, available=0, answered=0)

    for target, anchor in inventory["targets"].items():
        targets[target] = dict(anchor=anchor, practices=counts(), examples=counts())
    for q in sorted(inventory["questions"], key=lambda q: q["code"]):
        target, item = q["target"], q["code"]
        ref = dict(target=target, locator=q["locator"], code=item)
        if target not in targets:
            issues.append(dict(**ref, reason="unplaced"))
            continue
        totals = targets[target]["practices" if q["purpose"] else "examples"]
        totals["original"] += 1
        row = versions.get((target, item))
        if not row:
            issues.append(dict(**ref, reason="version_mismatch" if item in mismatches else "missing_item"))
            continue
        retired, status, current, gradeable, review, spec, vid, answered = row
        totals["parsed"] += 1
        totals["retired"] += int(bool(retired))
        totals["pending_review"] += int(status == 3)
        totals["answered"] += int(answered)
        ref["item_version_id"] = vid
        matched_versions[item] = vid
        missing = sorted(set(q["parts"]) - set(part_keys(_parse_provenance(spec))))
        if missing:
            issues.append(dict(**ref, reason="missing_parts", parts=missing))
        if not retired and current and status == 4 and gradeable:
            totals["available"] += 1
        else:
            reasons = [e["rule"] for e in review.get("exceptions", []) if "rule" in e]
            reason = "pending_review" if status == 3 else "retired" if retired else "not_current"
            issues.append(dict(**ref, reason=reason, rules=reasons, retired=bool(retired)))
    for target, row in targets.items():
        p = row["practices"]
        row["practice_state"] = ("available" if p["available"] else "explanation_only" if not p["original"]
                                 else "pending_review" if p["pending_review"] else "unavailable")
        if p["original"] and not p["available"]:
            issues.append(dict(target=target, locator=row["anchor"], reason="no_available_practice"))
    visuals = {tuple(row) for row in db.execute(
        "SELECT k.code,v.path FROM visual v JOIN knowledge_point k ON k.id=v.knowledge_point_id "
        "JOIN chapter c ON c.id=k.chapter_id WHERE c.code=?", (code,))}
    for visual in inventory["visuals"]:
        key, path = visual["knowledge_point_id"], visual["path"]
        if (key, path) not in visuals or not (ROOT / path).is_file():
            issues.append(dict(target=key, locator=visual["id"], path=path, reason="missing_visual"))
    return dict(chapter_code=code, source=inventory["source"], source_sha256=sha,
                targets=targets, item_versions=matched_versions, issues=issues)
