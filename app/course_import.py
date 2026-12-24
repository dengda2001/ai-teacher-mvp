"""Append a review-bank chapter as a draft. No publication or student writes."""
import argparse
import json
import sqlite3
import time
from collections import Counter
from contextlib import closing
from pathlib import Path

from app.course_coverage import bank_inventory, coverage_report
from app.plan_store import register_chapter_plan
from app.import_review import AUTO_APPROVED, evaluate_item, review_note
from domain.multipart import parse_spec


def read_course(bank: Path, plan: dict) -> dict:
    code = plan["chapter_id"]
    with closing(sqlite3.connect(bank.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        source.row_factory = sqlite3.Row
        chapter = source.execute("SELECT * FROM chapter WHERE id=?", (code,)).fetchone()
        if not chapter or chapter["sha256"] != plan["sha256"]:
            raise ValueError("章节或教材版本与配置不一致")
        content = json.loads(chapter["content"])
        if content["chapter"]["id"] != code:
            raise ValueError("章节内容标识不一致")
        result = dict(content=content, plan=plan)
        for table in ("worked_example", "candidate"):
            result[table] = [dict(r) for r in source.execute(
                f"SELECT * FROM {table} WHERE chapter_id=? ORDER BY id", (code,))]
    result["inventory"] = bank_inventory(result)
    return result


def stage_course(
    db: sqlite3.Connection,
    bundle: dict,
    *,
    source_root: Path | str | None = None,
) -> dict:
    """Atomic, insert-only. Existing chapter codes are never overwritten."""
    plan = bundle["plan"]
    content = bundle["content"]
    code = plan["chapter_id"]
    skills = plan["skills"]
    if not skills or len(set(skills)) != len(skills):
        raise ValueError("教学节点为空或重复")
    now = int(time.time() * 1000)
    chapter = content["chapter"]
    points = {p["id"]: p for p in content["knowledge_points"]}
    teach = {f"{code}#{anchor}" for anchor in skills}
    if (not teach <= points.keys() or chapter["id"] != code
            or not teach <= {b["knowledge_point_id"] for b in content["lesson_blocks"] if b.get("text")}):
        raise ValueError("教学节点缺讲义或关联了其他章节")
    chosen = plan["practice"]
    covered = Counter()
    matched = set()
    for q in bundle["candidate"]:
        loc = q["locator"]
        if loc not in chosen:
            continue
        if (loc in matched or q["skill_id"] not in teach or not q["answer"]
                or not q["stem"] or json.loads(q["media"] or "[]")):
            raise ValueError(f"无法核对练习或依赖图示 {loc}")
        parse_spec(chosen[loc])
        covered[q["skill_id"]] += 1
        matched.add(loc)
    if matched != chosen.keys():
        raise ValueError(f"题源定位缺失：{sorted(chosen.keys() - matched)}")

    def insert(table, **values):
        values["created_at"] = now
        if table != "item_version":
            values["updated_at"] = now
        return db.execute(
            f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' for _ in values)})",
            tuple(values.values()),
        ).lastrowid

    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM chapter WHERE code=?", (code,)).fetchone():
            raise ValueError("已有同名章节，原版本保留")
        row = db.execute("SELECT id FROM subject WHERE code=?", (plan["subject_code"],)).fetchone()
        subject_id = row[0] if row else insert("subject", code=plan["subject_code"], name=plan["subject_name"])
        cid = insert("chapter", subject_id=subject_id, code=code, title=chapter["title"],
                     rel_path=chapter["rel_path"], ordinal=plan["ordinal"], status=0)
        ids = {}
        for key, point in points.items():
            if point["chapter_id"] != code or key != f"{code}#{point['anchor']}":
                raise ValueError("知识点与章节不匹配")
            n = min(3, covered[key])
            ids[key] = insert("knowledge_point", chapter_id=cid, code=key,
                              anchor=point["anchor"], title=point["title"], ordinal=point["ordinal"],
                              is_teachable=int(key in teach), is_required=int(key in teach),
                              assessment_mode=int(not n), min_evidence=n,
                              threshold=(1+n)/(2+n) if n else 1)
        for table in ("lesson_block", "equation"):
            for block in content[table+"s"]:
                if block["chapter_id"] != code:
                    raise ValueError("讲义与章节不匹配")
                text = block.get("text") or ""
                attrs = (dict(kind=2, text=text, payload=json.dumps(block, ensure_ascii=False))
                         if table == "lesson_block" else dict(format=0, body=text, plain=text))
                insert(table, knowledge_point_id=ids[block["knowledge_point_id"]], code=block["id"],
                       ordinal=block["ordinal"], **attrs)
        items = []
        unplaced = []
        auto_approved = 0
        pending_review = 0
        pending_codes = []
        for purpose, table in enumerate(("worked_example", "candidate")):
            for question in bundle[table]:
                key = question["skill_id"] or question["section_id"]
                if not key:
                    unplaced.append(question["id"])
                    continue
                if question["chapter_id"] != code or key not in ids:
                    raise ValueError("题目与章节不匹配")
                loc = question.get("locator") or question["id"]
                spec = chosen.get(loc) if purpose else None
                usable = bool(spec) or (not purpose and key in teach and question["answer"]
                                         and not json.loads(question["media"] or "[]"))
                payload = json.loads(question["payload"])
                ref = dict(chapter_id=code, sha256=plan["sha256"], locator=loc, source_id=question["id"])
                spec_payload = spec or {"type": "short_text"}
                decision = evaluate_item(
                    code=question["id"], purpose=purpose, stem=question["stem"],
                    answer=question["answer"], answer_type=4 if spec else 3,
                    gradeable=int(bool(usable)),
                    answer_spec=json.dumps(spec_payload, ensure_ascii=False),
                    media=json.loads(question["media"] or "[]"),
                    source_answer=question["answer"] if purpose else None,
                    source_sha256=plan["sha256"], source_refs=[ref],
                )
                approved = bool(usable) and decision["decision"] == AUTO_APPROVED
                item = insert("item", code=question["id"], knowledge_point_id=ids[key],
                              purpose=purpose, status=int(not usable))
                version = insert("item_version", item_id=item, version=1, stem=question["stem"],
                                 answer_type=4 if spec else 3, gradeable=int(bool(usable)),
                                 answer=question["answer"],
                                 answer_spec=json.dumps(spec_payload, ensure_ascii=False),
                                 solution_steps=json.dumps(payload.get("steps") or [], ensure_ascii=False),
                                 media=question["media"], source_refs=json.dumps([ref]),
                                 provenance=json.dumps({**ref, "review": decision}, ensure_ascii=False),
                                 status=4 if approved else 3, is_current=1 if approved else 0,
                                 reviewed_by=None, reviewed_at=now,
                                 review_note=review_note(decision))
                if usable:
                    items.append(version)
                    if approved:
                        auto_approved += 1
                    else:
                        pending_review += 1
                        pending_codes.append(question["id"])
        coverage = coverage_report(db, bundle.get("inventory") or bank_inventory(bundle))
    try:
        plan_info = register_chapter_plan(
            db,
            cid,
            source_root=source_root,
            expected_sha256=str(plan.get("sha256") or ""),
        )
    except Exception:
        plan_info = {"plan_version_id": None, "mode": "legacy_limited",
                     "capability": "limited", "reason": "plan_registration_failed"}
    return dict(coverage=coverage, chapter_id=cid, code=code, skills=len(teach), practices=len(matched),
                preview_versions=items, unplaced=unplaced, visuals_pending=len(content["visuals"]),
                review={"auto_approved": auto_approved, "pending_review": pending_review,
                        "pending": pending_codes},
                plan=plan_info, plan_version_id=plan_info.get("plan_version_id"))


def main():
    cli = argparse.ArgumentParser(description="导入待审章节至已有课程库，不发布")
    cli.add_argument("bank", type=Path)
    cli.add_argument("plan", type=Path)
    cli.add_argument("database", type=Path)
    args = cli.parse_args()
    bundle = read_course(args.bank, json.loads(args.plan.read_text(encoding="utf-8")))
    with closing(sqlite3.connect(args.database.resolve().as_uri()+"?mode=rw", uri=True)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        print(json.dumps(stage_course(db, bundle), ensure_ascii=False))


if __name__ == "__main__":
    main()
