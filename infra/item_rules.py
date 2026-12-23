"""Data files for original imported content and read-only review annotations."""
import json
from functools import cache
from pathlib import Path


@cache
def rules(name: str) -> dict:
    path = Path(__file__).resolve().parents[1] / "data" / "rules" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def supplement_legacy_item(item: dict) -> None:
    """Attach written criteria to matching legacy seed rows without mutating storage.

    Old databases keep review_note='seeded from ch23 source'; new seeds use
    auto-approved/pending-review markers. Matching uses the stable item code and
    rule version so both generations keep the legacy written criteria.
    """
    if item.get("answer_type") != 0 or not item.get("answer_spec"):
        return
    key = item.get("item_code", "").replace(":q:", ":", 1)
    rule = rules("practice").get(key)
    if not rule or item.get("version") != rule.get("version"):
        return
    source = rule["answer_spec"]
    if not source.get("written"):
        return
    spec = json.loads(item["answer_spec"])
    if spec.get("fields") != source["fields"]:
        return
    old = spec.get("written")
    if old and old != [{k: v for k, v in p.items() if k != "distinct_group"} for p in source["written"]]:
        return
    spec["written"] = source["written"]
    item["answer_spec"] = json.dumps(spec, ensure_ascii=False)
