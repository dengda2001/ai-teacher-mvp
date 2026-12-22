"""Source locations and teaching constraints for the offline review bank."""
from __future__ import annotations

from collections import defaultdict

from app.ch23_source import Node
from infra.item_rules import rules

# A worksheet location is provenance, not evidence for any one skill.
COLLECTIONS = {
    "overview", "review", "recap", "workbook", "workbook-index", "exam", "exam-practice",
    "practice-index", "practice", "sec-practice", "original-questions", "formula-sheet",
    "start", "lessonTitle", "quiz", "summary",
}


def source_locations(root: Node, knowledge_points: list[dict]) -> dict[str, str]:
    """Map a chapter-local DOM locator to its nearest enclosing exported section."""
    anchors = {k["anchor"]: k["id"] for k in knowledge_points}
    result = {}
    index = worked = 0

    def walk(node, section):
        nonlocal index, worked
        for child in node.children:
            index += 1  # Includes text nodes, as in ch23_source.find_all(root).
            element_id = child.get("id")
            current = anchors.get(element_id, section)
            keys = [f"element-{index}"]
            if element_id:
                keys.append(element_id)
            if child.has_cls("worked-example"):
                worked += 1
                keys.append(f"worked-example-{worked}")
            if child.tag == "fieldset" and child.get("data-q"):
                keys.append(f"review-q{child.get('data-q')}")
            if current:
                for key in keys:
                    result[key] = current
            walk(child, current)

    walk(root, None)
    return result


def section_for(item: dict, locations: dict, sections: dict) -> tuple[str | None, str | None]:
    section = item.get("knowledge_point_id")
    if not section:
        anchor = item.get("anchor", "").split("/")[0]
        section = locations.get(anchor)
    if not section:
        return None, None
    if section not in sections:
        raise ValueError(f"Unknown source section: {section}")
    return section, None if sections[section] in COLLECTIONS else section


def visual_links(visuals):
    by_item = defaultdict(list)
    for asset in visuals:
        if asset.get("owner_kind") in ("example", "question") and asset.get("owner_key"):
            by_item[asset["owner_key"]].append(asset)
    return by_item


def teaching_constraints(key: str) -> dict:
    """Review metadata only. No candidate is eligible for live selection."""
    return dict(rules("constraints").get(key, {}))
