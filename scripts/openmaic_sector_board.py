"""Replace only the reviewed sector-fraction presentation in an isolated rehearsal."""
from copy import deepcopy
from hashlib import sha256
import re

from app import openmaic_guided_board as guided
from app import openmaic_scenes as scenes
from scripts.openmaic_preview import COURSES, ROOT

SPEC = ROOT / "content/openmaic_boards/maths_circles.sector.guided.json"


def source_svg(ref):
    path = COURSES["maths_circles"][0]
    data = (ROOT / path).read_bytes()
    if ref["path"] != path or sha256(data).hexdigest() != ref["sha256"]:
        raise ValueError("board_source_changed")
    images = re.findall(rb'<svg [^>]*aria-label="Sector: the same sector OPQ.*?</svg>', data)
    if len(images) != 1 or sha256(images[0]).hexdigest() != ref["svg_sha256"]:
        raise ValueError("board_source_image_missing")
    return images[0]


def decorate(plans):
    spec = guided.load_spec(SPEC)
    ref = spec["source_refs"][0]
    result = deepcopy(plans)
    anchors = [p for p in result if p["segment_id"] == "circles:seg:3"]
    if len(anchors) != 1:
        raise ValueError("board_anchor_missing")
    plan = anchors[0]
    evidence = plan["evidence"]
    if (plan["kp_id"] != spec["kp_id"] or plan["target"] != "circles"
            or evidence["relations"][0]["id"] != "rel_sector_fraction"
            or not any(r["sha256"] == ref["sha256"] and r["path"] == ref["path"]
                       for r in evidence["sourceRefs"])):
        raise ValueError("board_anchor_mismatch")
    compiled = guided.build_plan(plan, spec, source_svg=source_svg(ref))
    board = plan["board"] = compiled["board"]
    board.update(preview_only=True, review="pending", anchorId=plan["segment_id"])
    plan["scene_type"] = "interactive"
    evidence["action"] = compiled["evidence"]["action"]
    scene = plan["scene"]
    scene.update(type="interactive", content=compiled["scene"]["content"], actions=compiled["scene"]["actions"])
    seed = scene["id"] + board["spec_sha256"] + board["template_sha256"]
    for index, action in enumerate(scene["actions"]):
        action["id"] = scenes._action_id(seed, index)
    if scenes.validate_scene_plan(plan):
        raise ValueError("invalid_sector_board")
    return result
