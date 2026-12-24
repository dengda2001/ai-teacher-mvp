"""Deterministic import review: automatic pass plus a teacher exception queue.

教材导入先做确定性检查：通过者记录为 auto_approved，可由运行时选取；
失败或需要教师判断者记录为 pending_review（status=3, is_current=0），
进入例外队列且不进入新题池。AI 生成的候选题仍不自动发布。
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sqlite3
from pathlib import Path
from typing import Any, Callable

from domain.multipart import parse_spec

RULE_SET = "import-review-v1"
AUTO_APPROVED = "auto_approved"
PENDING_REVIEW = "pending_review"

WIDE_TOLERANCE_RATIO = 0.02
WIDE_TOLERANCE_MIN_ABS = 1.0

_DRAWING = re.compile(r"\b(draw|sketch|plot|construct)\b", re.I)
_TASK_VERB = re.compile(
    r"\b(state|explain|describe|calculate|give|draw|sketch|plot|construct|select|"
    r"compare|find|determine|identify|list|suggest|write|name|define|justify|why|how)\b",
    re.I,
)
_SENTENCE_SPLIT = re.compile(r"(?<!\d)[.!?]+(?:\s+|$)")
_SUBPART_MARK = re.compile(r"(?:^|\s)\(?[a-e1-9][\).]\s+")
_VISUAL_REF = re.compile(r"\b(graph|diagram|figure|chart)\b", re.I)


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _finite_number(value: Any) -> bool:
    return (
        type(value) in (int, float)
        and math.isfinite(float(value))
    )


def item_checksum(
    *,
    code: str,
    stem: str,
    answer: str | None,
    answer_type: int,
    gradeable: int,
    answer_spec: Any,
    media: Any = None,
    source_refs: Any = None,
) -> str:
    """Stable checksum of the content checked by the rules."""
    payload = {
        "code": code,
        "stem": stem,
        "answer": answer,
        "answer_type": int(answer_type),
        "gradeable": int(gradeable),
        "answer_spec": _json_value(answer_spec),
        "media": _json_value(media if media is not None else []),
        "source_refs": _json_value(source_refs if source_refs is not None else []),
    }
    digest = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def _number_forms(value: int | float) -> list[str]:
    numeric = float(value)
    forms: set[str] = set()
    if numeric.is_integer():
        forms.add(str(int(numeric)))
    for text in (
        f"{numeric:.6f}",
        f"{numeric:.4f}",
        f"{numeric:.3f}",
        f"{numeric:.2f}",
        f"{numeric:.1f}",
        repr(numeric),
    ):
        trimmed = text.rstrip("0").rstrip(".") if "." in text else text
        if trimmed and trimmed not in ("-0", "0"):
            forms.add(trimmed)
    return sorted(forms)


def _normalize_answer(text: str) -> str:
    return re.sub(r"[\s,]", "", text.replace("−", "-").replace("–", "-"))


def _top_level_fields(spec: dict[str, Any]) -> list[dict[str, Any]]:
    if spec.get("type") == "multi_part":
        return []
    fields = spec.get("fields")
    return fields if isinstance(fields, list) else []


def _validate_spec(answer_type: int, spec: Any) -> list[str]:
    if not isinstance(spec, dict):
        return ["answer_spec 不是 JSON 对象"]
    errors: list[str] = []
    spec_type = spec.get("type")
    if answer_type == 0:
        if spec_type not in ("numeric", "mixed") and not spec.get("fields"):
            errors.append(f"numeric 题需要 numeric/mixed 规格，实际 {spec_type!r}")
        fields = spec.get("fields")
        if not isinstance(fields, list) or not fields:
            errors.append("numeric 规格缺少 fields")
        else:
            seen: set[str] = set()
            for field in fields:
                if not isinstance(field, dict):
                    errors.append("field 不是对象")
                    continue
                key = field.get("key")
                if not isinstance(key, str) or not key.strip():
                    errors.append("field 缺少 key")
                elif key in seen:
                    errors.append(f"重复 field key: {key}")
                else:
                    seen.add(key)
                if not _finite_number(field.get("value")):
                    errors.append(f"field {key!r} 缺少数值 answer")
                tolerance = field.get("tolerance", 0)
                if not _finite_number(tolerance) or float(tolerance) < 0:
                    errors.append(f"field {key!r} 的 tolerance 非法")
                if "unit" in field and not isinstance(field["unit"], str):
                    errors.append(f"field {key!r} 的 unit 非法")
        written = spec.get("written")
        if written is not None:
            if not isinstance(written, list):
                errors.append("written 必须是列表")
            else:
                keys: set[str] = set()
                for part in written:
                    if not isinstance(part, dict):
                        errors.append("written 项不是对象")
                        continue
                    key = part.get("key")
                    if not isinstance(key, str) or not key.strip():
                        errors.append("written 项缺少 key")
                    elif key in keys:
                        errors.append(f"重复 written key: {key}")
                    else:
                        keys.add(key)
                    rubric = part.get("rubric")
                    if not isinstance(rubric, str) or not rubric.strip():
                        errors.append(f"written 项 {key!r} 缺少 rubric")
                    group = part.get("distinct_group")
                    if group is not None and (not isinstance(group, str) or not group.strip()):
                        errors.append(f"written 项 {key!r} 的 distinct_group 非法")
    elif answer_type == 3:
        if spec_type != "short_text":
            errors.append(f"short_text 题需要 short_text 规格，实际 {spec_type!r}")
        parts = spec.get("parts")
        if parts is not None:
            if not isinstance(parts, list) or not parts:
                errors.append("parts 必须是非空列表")
            else:
                for part in parts:
                    if not isinstance(part, dict) or not str(part.get("key") or "").strip() \
                            or not str(part.get("rubric") or "").strip():
                        errors.append("分问缺少 key 或 rubric")
    elif answer_type == 4:
        try:
            parse_spec(spec)
        except (ValueError, TypeError) as exc:
            errors.append(f"multi_part 规格非法: {exc}")
    elif answer_type in (1, 2):
        if not spec_type:
            errors.append("缺少 answer_spec.type")
    else:
        errors.append(f"未知 answer_type: {answer_type}")
    return errors


def _task_sentence_count(stem: str) -> int:
    sentences = [part.strip() for part in _SENTENCE_SPLIT.split(stem) if part.strip()]
    return sum(1 for sentence in sentences if _TASK_VERB.search(sentence))


def _extracted_pairs(extracted: Any) -> list[tuple[float, str]]:
    data = _json_value(extracted)
    if isinstance(data, dict):
        if "value_list" in data:
            data = _json_value(data["value_list"])
        elif "fields" in data:
            data = data["fields"]
    if not isinstance(data, list):
        return []
    pairs: list[tuple[float, str]] = []
    for entry in data:
        if isinstance(entry, dict):
            value, unit = entry.get("value"), entry.get("unit", "")
        elif isinstance(entry, list) and len(entry) >= 2:
            value, unit = entry[-2], entry[-1] if len(entry) > 2 else ""
        else:
            continue
        if _finite_number(value):
            pairs.append((float(value), str(unit or "")))
    return pairs


def _compare_extracted(seed_fields: list[dict[str, Any]], extracted: Any) -> str | None:
    extracted_pairs = _extracted_pairs(extracted)
    if not extracted_pairs:
        return None
    seed_pairs = [(float(field["value"]), str(field.get("unit", ""))) for field in seed_fields]
    if seed_pairs != extracted_pairs:
        return f"seed={seed_pairs} extracted={extracted_pairs}"
    return None


def evaluate_item(
    *,
    code: str,
    purpose: int,
    stem: str,
    answer: str | None,
    answer_type: int,
    gradeable: int,
    answer_spec: Any,
    media: Any = None,
    source_answer: str | None = None,
    source_sha256: str | None = None,
    declared_review_flags: list[Any] | tuple[Any, ...] = (),
    media_exists: Callable[[str], bool] | None = None,
    extracted_spec: Any = None,
    seed_verified: bool | None = None,
    source_refs: Any = None,
) -> dict[str, Any]:
    """Evaluate one imported item and return its review decision record."""
    exceptions: list[dict[str, str]] = []
    advisories: list[dict[str, str]] = []
    checks: dict[str, str] = {}

    def fail(check: str, rule: str, detail: str) -> None:
        checks[check] = "fail"
        exceptions.append({"rule": rule, "detail": detail})

    def advise(rule: str, detail: str) -> None:
        advisories.append({"rule": rule, "detail": detail})

    stem_text = str(stem or "")
    answer_text = str(answer or "")

    if not stem_text.strip() or not answer_text.strip():
        detail = []
        if not stem_text.strip():
            detail.append("stem")
        if not answer_text.strip():
            detail.append("answer")
        fail("stem_answer_present", "missing_stem" if not stem_text.strip() else "missing_answer",
             "missing " + ",".join(detail))
    else:
        checks["stem_answer_present"] = "pass"

    spec = _json_value(answer_spec)
    spec_errors = _validate_spec(int(answer_type), spec)
    if spec_errors:
        fail("answer_spec_scorable", "invalid_answer_spec", "; ".join(spec_errors))
        spec_dict: dict[str, Any] = spec if isinstance(spec, dict) else {}
    else:
        checks["answer_spec_scorable"] = "pass"
        spec_dict = spec

    if int(gradeable) == 0:
        fail("scorable_item", "unscorable_item", "gradeable=0")
    else:
        checks["scorable_item"] = "pass"

    if int(purpose) == 1 and _DRAWING.search(stem_text):
        fail("manual_drawing_grading", "manual_drawing_grading",
             "stem asks for a drawing; text cannot prove drawing mastery")
    else:
        checks["manual_drawing_grading"] = "pass"

    if int(purpose) == 1 and int(answer_type) == 3 and not any(
        spec_dict.get(key) for key in ("parts", "written")
    ):
        task_count = _task_sentence_count(stem_text)
        marker_count = len(_SUBPART_MARK.findall(stem_text))
        subparts = max(task_count, marker_count)
        if subparts > 1:
            fail("multi_subpart_rubric", "multi_subpart_without_rubric",
                 f"{subparts} sub-questions detected without per-part rubric")
        else:
            checks["multi_subpart_rubric"] = "pass"
            if int(gradeable) > 0 and not _DRAWING.search(stem_text):
                advise("short_text_without_rubric",
                       "single-part short_text has a reference answer but no explicit rubric")
    else:
        checks["multi_subpart_rubric"] = "pass"

    fields = _top_level_fields(spec_dict) if not spec_errors else []
    tolerance_failures: list[str] = []
    for field in fields:
        if not isinstance(field, dict) or not _finite_number(field.get("value")):
            continue
        value = float(field["value"])
        tolerance = field.get("tolerance", 0)
        if not _finite_number(tolerance):
            continue
        tolerance = float(tolerance)
        if tolerance >= WIDE_TOLERANCE_MIN_ABS and abs(value) > 0:
            ratio = abs(tolerance / value)
            if ratio > WIDE_TOLERANCE_RATIO:
                tolerance_failures.append(
                    f"{field.get('key')}: tolerance {tolerance:g} is {ratio:.2%} of {value:g}"
                )
    if tolerance_failures:
        checks["tolerance_band"] = "fail"
        for detail in tolerance_failures:
            exceptions.append({"rule": "wide_tolerance", "detail": detail})
    else:
        checks["tolerance_band"] = "pass"

    declared = list(declared_review_flags or ())
    if declared:
        checks["declared_review_flags"] = "fail"
        for flag in declared:
            if isinstance(flag, dict):
                rule = str(flag.get("rule") or "declared_exception")
                detail = str(flag.get("detail") or "declared in import review rules")
            else:
                rule = str(flag)
                detail = "declared in import review rules"
            exceptions.append({"rule": rule, "detail": detail})
    else:
        checks["declared_review_flags"] = "pass"

    media_value = _json_value(media if media is not None else [])
    media_failures: list[str] = []
    if media_value in (None, ""):
        media_value = []
    if not isinstance(media_value, list):
        media_failures.append("media 不是列表")
    else:
        for index, ref in enumerate(media_value, 1):
            if isinstance(ref, str):
                path = ref
            elif isinstance(ref, dict):
                path = ref.get("path") or ref.get("asset_path")
                if not path and not (ref.get("id") or ref.get("code")):
                    media_failures.append(f"media[{index}] 缺少 path/id")
                    continue
                if not path:
                    media_failures.append(f"media[{index}] 仅有 id，无法验证渲染: {ref.get('id') or ref.get('code')}")
                    continue
            else:
                media_failures.append(f"media[{index}] 格式非法")
                continue
            exists = media_exists(path) if media_exists is not None else Path(path).exists()
            if not exists:
                media_failures.append(f"media 文件不存在: {path}")
            elif Path(path).suffix.lower() == ".svg":
                try:
                    import xml.etree.ElementTree as ET

                    ET.parse(path)
                except Exception as exc:  # noqa: BLE001 - report unrenderable asset
                    media_failures.append(f"SVG 无法解析: {path} ({exc})")
    if media_failures:
        checks["media_references"] = "fail"
        for detail in media_failures:
            exceptions.append({"rule": "missing_media_asset", "detail": detail})
    else:
        checks["media_references"] = "pass"

    if source_answer is not None and fields:
        normalized = _normalize_answer(str(source_answer))
        missing_values: list[str] = []
        for field in fields:
            if not isinstance(field, dict) or not _finite_number(field.get("value")):
                continue
            forms = _number_forms(field["value"])
            if forms and not any(form in normalized for form in forms):
                missing_values.append(f"{field.get('key')}={field.get('value')}")
        if missing_values:
            checks["source_answer_values"] = "fail"
            exceptions.append({
                "rule": "seed_value_missing_from_source",
                "detail": "seed values not found in reference answer: " + ", ".join(missing_values),
            })
        else:
            checks["source_answer_values"] = "pass"
    else:
        checks["source_answer_values"] = "skipped"

    if extracted_spec is not None:
        mismatch = _compare_extracted(fields, extracted_spec) if fields else None
        if mismatch is None:
            checks["extracted_spec_match"] = "pass"
        elif (seed_verified if seed_verified is not None
              else checks.get("source_answer_values") == "pass"):
            checks["extracted_spec_match"] = "advisory"
            advisories.append({"rule": "extracted_spec_mismatch", "detail": mismatch})
        else:
            fail("extracted_spec_match", "extracted_spec_mismatch", mismatch)
    else:
        checks["extracted_spec_match"] = "skipped"

    if int(purpose) == 1 and int(gradeable) > 0 and not media_value and _VISUAL_REF.search(stem_text):
        advise("visual_reference_unbound",
               "stem refers to a visual but item media is empty; bind item media during review")

    decision = PENDING_REVIEW if exceptions else AUTO_APPROVED
    checksum = item_checksum(
        code=code,
        stem=stem_text,
        answer=answer_text,
        answer_type=answer_type,
        gradeable=gradeable,
        answer_spec=answer_spec,
        media=media if media is not None else [],
        source_refs=source_refs,
    )
    passed = sorted(name for name, status in checks.items() if status == "pass")
    failed = sorted({entry["rule"] for entry in exceptions})
    return {
        "rule_set": RULE_SET,
        "decision": decision,
        "decided_by": "auto_rules",
        "checks": checks,
        "rules_passed": passed,
        "rules_failed": failed,
        "exceptions": exceptions,
        "advisories": advisories,
        "checksum": checksum,
        "source_sha256": source_sha256,
    }


def review_note(decision: dict[str, Any]) -> str:
    if decision["decision"] == AUTO_APPROVED:
        return f"auto-approved: {RULE_SET} ({','.join(decision.get('rules_passed') or [])})"
    return f"pending review: {RULE_SET} ({','.join(decision.get('rules_failed') or [])})"


def _parse_provenance(value: Any) -> dict[str, Any]:
    data = value
    if isinstance(value, str) and value.strip():
        try:
            data = json.loads(value)
        except json.JSONDecodeError:
            data = {}
    return data if isinstance(data, dict) else {}


def load_review_rows(conn: sqlite3.Connection, chapter_code: str | None = None) -> list[dict[str, Any]]:
    sql = (
        "SELECT i.code AS code, i.purpose AS purpose, i.status AS item_status, "
        "iv.id AS item_version_id, iv.status AS version_status, iv.is_current AS is_current, "
        "iv.review_note AS review_note, iv.provenance AS provenance "
        "FROM item i JOIN item_version iv ON iv.item_id=i.id "
        "JOIN knowledge_point kp ON kp.id=i.knowledge_point_id "
        "JOIN chapter c ON c.id=kp.chapter_id "
    )
    params: list[Any] = []
    if chapter_code is not None:
        sql += "WHERE c.code=? "
        params.append(chapter_code)
    sql += "ORDER BY i.id, iv.version"
    conn.row_factory = sqlite3.Row
    rows = []
    for row in conn.execute(sql, params).fetchall():
        provenance = _parse_provenance(row["provenance"])
        review = provenance.get("review") if isinstance(provenance, dict) else None
        rows.append({
            "code": row["code"],
            "purpose": int(row["purpose"]),
            "item_kind": "example" if int(row["purpose"]) == 0 else "question",
            "item_status": int(row["item_status"]),
            "item_version_id": int(row["item_version_id"]),
            "version_status": int(row["version_status"]),
            "is_current": int(row["is_current"]),
            "review_note": row["review_note"],
            "review": review if isinstance(review, dict) else None,
        })
    return rows


def build_report(conn: sqlite3.Connection, chapter_code: str | None = None) -> dict[str, Any]:
    auto: list[dict[str, Any]] = []
    teacher_approved: list[dict[str, Any]] = []
    pending: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    advisories: list[dict[str, Any]] = []
    source_sha256: str | None = None
    retired = 0
    rows = load_review_rows(conn, chapter_code)
    for row in rows:
        if row["item_status"] == 1:
            retired += 1
        review = row["review"]
        if review is None:
            review = {
                "decision": PENDING_REVIEW,
                "decided_by": "unreviewed",
                "exceptions": [{"rule": "review_missing", "detail": "legacy row without provenance.review"}],
                "rules_passed": [],
                "checksum": None,
            }
        if source_sha256 is None and review.get("source_sha256"):
            source_sha256 = str(review["source_sha256"])
        entry = {
            "code": row["code"],
            "item_kind": row["item_kind"],
            "item_version_id": row["item_version_id"],
            "version_status": row["version_status"],
            "is_current": row["is_current"],
            "review_note": row["review_note"],
            "checksum": review.get("checksum"),
            "decision": review.get("decision"),
            "decided_by": review.get("decided_by"),
        }
        decision = review.get("decision")
        if decision == AUTO_APPROVED:
            entry["rules_passed"] = list(review.get("rules_passed") or [])
            auto.append(entry)
        elif decision == "teacher_approved":
            entry["rules_passed"] = list(review.get("rules_passed") or [])
            teacher_approved.append(entry)
        elif decision == "teacher_rejected" or row["version_status"] == 5:
            entry["exceptions"] = list(review.get("exceptions") or [])
            rejected.append(entry)
        else:
            entry["exceptions"] = list(review.get("exceptions") or [])
            pending.append(entry)
        for advisory in review.get("advisories") or []:
            advisories.append({"code": row["code"], **advisory})
    return {
        "rule_set": RULE_SET,
        "chapter_code": chapter_code,
        "source_sha256": source_sha256,
        "counts": {
            "total": len(rows),
            "auto_approved": len(auto),
            "teacher_approved": len(teacher_approved),
            "pending_review": len(pending),
            "rejected": len(rejected),
            "retired": retired,
        },
        "auto_approved": auto,
        "teacher_approved": teacher_approved,
        "pending_review": pending,
        "rejected": rejected,
        "advisories": advisories,
    }


def pending_review_queue(
    conn: sqlite3.Connection, chapter_code: str | None = None
) -> list[dict[str, Any]]:
    report = build_report(conn, chapter_code)
    return report["pending_review"]


def report_for_db(db_path: str | Path, chapter_code: str | None = None) -> dict[str, Any]:
    conn = sqlite3.connect(str(db_path))
    try:
        return build_report(conn, chapter_code)
    finally:
        conn.close()


def write_report(
    conn: sqlite3.Connection, output_path: str | Path, chapter_code: str | None = None,
    *, coverage: dict | None = None,
) -> dict[str, Any]:
    report = build_report(conn, chapter_code)
    if coverage is not None:
        report["coverage"] = coverage
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report
