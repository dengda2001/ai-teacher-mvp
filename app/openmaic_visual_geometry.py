"""Conservative endpoint repair for isolated previews of static circular constructions."""
from copy import deepcopy
from math import cos, dist, radians, sin

from app.openmaic_new_book import _json, _sha


def _at(arc, degrees):
    angle = radians(degrees)
    return (arc["cx"] + arc["r"] * cos(angle), arc["cy"] + arc["r"] * sin(angle))


def _ends(line):
    return [(line["x1"], line["y1"]), (line["x2"], line["y2"])]


def _repair(spec, arc):
    objects = spec["objects"]
    center = (arc["cx"], arc["cy"])
    radius = arc["r"]
    lines = [o for o in objects if o["type"] == "line"]
    rays = [o for o in lines if center in _ends(o)]
    if not rays:
        return
    if len(rays) != 2:
        raise ValueError("ambiguous_radii")
    points = [_at(arc, arc[key]) for key in ("start", "end")]
    mapping = {}
    for ray in rays:
        tip = next(p for p in _ends(ray) if p != center)
        matches = [p for p in points if dist(p, tip) <= radius * 0.15]
        if len(matches) != 1 or matches[0] in mapping.values():
            raise ValueError("ambiguous_arc_endpoint")
        mapping[tip] = matches[0]
    chords = [o for o in lines if set(_ends(o)) == set(mapping)]
    triangles = [o for o in objects if o["type"] == "polygon" and
                 set(map(tuple, o["points"])) == {center, *mapping}]
    actions = [a for step in spec["steps"] for a in step["actions"]]
    if any(a["type"] == "move" for a in actions):
        raise ValueError("moving_construction")
    for obj in objects:
        if obj["type"] in ("line", "arrow"):
            for i, point in enumerate(_ends(obj), 1):
                if point in mapping:
                    obj[f"x{i}"], obj[f"y{i}"] = mapping[point]
        elif obj["type"] in ("polygon", "polyline"):
            obj["points"] = [list(mapping.get(tuple(p), p)) for p in obj["points"]]
        elif obj["type"] == "point":
            point = (obj["cx"], obj["cy"])
            if point in mapping:
                obj["cx"], obj["cy"] = mapping[point]
    # A small detached patch introduced with the chord and triangle cannot
    # represent their circular remainder. Keep its timing and role.
    for step in spec["steps"]:
        shown = {a["target"] for a in step["actions"] if a["type"] in ("draw", "show")}
        patches = [o for o in objects if o["type"] == "rect" and o["id"] in shown]
        if not patches or not any(c["id"] in shown for c in chords):
            continue
        sweep = arc["end"] - arc["start"]
        if (len(patches) != 1 or len(chords) != 1 or len(triangles) != 1
                or triangles[0]["id"] not in shown or sweep >= 180):
            raise ValueError("ambiguous_circular_region")
        patch = patches[0]
        mid = (patch["x"]+patch["width"]/2, patch["y"]+patch["height"]/2)
        if (max(patch["width"], patch["height"]) > radius/4 or not radius < dist(center, mid) < 1.4*radius
                or min(dist(mid, _at(arc, arc["start"]+sweep*i/30)) for i in range(31)) > radius/3
                or any(a["type"] == "interact" and a["target"] == patch["id"] for a in actions)):
            raise ValueError("ambiguous_region_patch")
        if not any(a["type"] == "fill" and a["target"] == patch["id"] for a in actions):
            if len(step["actions"]) >= 16:
                raise ValueError("region_action_limit")
            position = next(i for i, action in enumerate(step["actions"]) if action["target"] == patch["id"])
            step["actions"].insert(position + 1, dict(type="fill", target=patch["id"]))
        objects[objects.index(patch)] = dict(
            id=patch["id"], role=patch["role"], type="polygon",
            points=[list(points[0])] + [list(_at(arc, arc["start"]+sweep*i/30))
                                        for i in range(1, 30)] + [list(points[1])])


def correct_geometry(original):
    spec = deepcopy(original)
    circles = {(o["cx"], o["cy"], o["r"]) for o in spec["objects"] if o["type"] == "circle"}
    arcs = [o for o in spec["objects"] if o["type"] == "arc"
            and (o["cx"], o["cy"], o["r"]) in circles]
    if len(arcs) > 1:
        raise ValueError("ambiguous_circular_construction")
    if arcs:
        _repair(spec, arcs[0])
    return spec, dict(original_sha256=_sha(_json(original)), corrected_sha256=_sha(_json(spec)))
