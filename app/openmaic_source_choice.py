"""Source-bound four-option rehearsal items and a verified perimeter fallback."""
from copy import deepcopy
import re

VERSION = "source-choice-v1"


def with_prediction(spec, context):
    """Insert a speech boundary before a model formula only if the book confirms it."""
    if (context["language"] != "zh" or spec["mode"] not in ("drawing", "formula")
            or len(context["teacher_script"]) >= 40
            or any(step["phase"] != "explain" for step in spec["steps"])):
        return spec, context, None
    quotes = {q["selector"]: q["text"] for q in context["source_quotes"]}
    formulas = {o["id"]: o["text"] for o in spec["objects"] if o["type"] == "formula"}
    for index, step in enumerate(spec["steps"]):
        unit = context["teacher_script"][index]
        ref = unit.get("source_ref")
        if not index or ref not in spec["source_refs"] or "周长" not in unit["text"]:
            continue
        for action in step["actions"]:
            if action["type"] != "show":
                continue
            match = re.fullmatch(r"P=([a-z])\+2([a-z])", re.sub(r"\s", "", formulas.get(action["target"], "")))
            if not match:
                continue
            x, y = match.groups()
            if x == y or not re.search(rf"\bperimeter\s*=\s*{x}\s*\+\s*2{y}(?=[,.;]|$)", quotes[ref], re.I):
                continue
            # Retain the noun from the verified teacher line, without reading its answer.
            label = re.search(r"(?:沿|^|[，：。])([\u4e00-\u9fff]{1,4})的周长", unit["text"])
            if not label:
                continue
            prompt = f"用手指沿{label[1]}的边界走一圈。你会选哪个式子来表示周长？"
            options = [f"A) {x}", f"B) {x} + {y}", f"C) {x} + 2{y}", f"D) 2{x} + {y}"]
            cue = dict(prompt=prompt, promptVersion=VERSION, options=options,
                       action_index=index * 2 + 1, freeResponse=True)
            return _insert(spec, context, index, cue)
    return spec, context, None


def feedback(cue, choice):
    x = cue["options"][0][3:]
    y = cue["options"][1][-1]
    return {
        "A": f"你只算了 {x}。从起点走回起点，还得经过两段长度为 {y} 的边。",
        "B": f"你已经加上了一段 {y}。再走一遍，回到起点的另一段 {y} 也要算进去。",
        "C": f"对了！沿边界走一圈，{x} 经过一次，{y} 经过两次，合起来就是 {x} + 2{y}。",
        "D": f"再数一次重复的是哪段。{x} 只经过一次，两段相等的边长度都是 {y}。",
    }[choice]


def public_plans(plans):
    """Only the signed authoring store and the server controller need answer keys."""
    return [{key: value for key, value in p.items() if key != "prediction_key"} for p in plans]


def structured_prediction(spec, context, version, question):
    """Bind a rehearsal-only four-choice item to a previously unseen visual target."""
    keys = {"schema", "candidate_version", "source_page", "source_sha", "kp_id", "source_ref",
            "reveal_index", "reveal_target", "prompt", "options", "correct", "feedback"}
    if not isinstance(question, dict) or set(question) != keys or question["schema"] != VERSION:
        raise ValueError("prediction_schema")
    q = question
    if (q["candidate_version"] != version or q["source_page"] != context["source_page"]
            or q["source_sha"] != context["source_sha"] or q["kp_id"] != context["kp"]["target"]
            or q["kp_id"] != spec["kp_id"] or q["source_ref"] not in spec["source_refs"]
            or not any(item["selector"] == q["source_ref"] for item in context["source_quotes"])):
        raise ValueError("prediction_source")
    i = q["reveal_index"]
    target = q["reveal_target"]
    steps = spec["steps"]
    if (type(i) is not int or not 0 <= i < len(steps) or len(steps) >= 40
            or spec["mode"] == "static" or any(step["phase"] != "explain" for step in steps)
            or context["teacher_script"][i].get("source_ref") != q["source_ref"]
            or not any(a["target"] == target and a["type"] in ("show", "draw") for a in steps[i]["actions"])
            or any(a["target"] == target for step in steps[:i] for a in step["actions"])):
        raise ValueError("prediction_reveal")

    def valid(text, limit):
        return isinstance(text, str) and 0 < len(text) <= limit and text == text.strip() and text.isprintable()

    def four(values, limit):
        return (isinstance(values, dict) and set(values) == set("ABCD")
                and all(valid(v, limit) for v in values.values())
                and len({v.casefold() for v in values.values()}) == 4)

    if (not valid(q["prompt"], 300) or not four(q["options"], 57)
            or q["correct"] not in tuple("ABCD") or not four(q["feedback"], 500)):
        raise ValueError("prediction_options")
    cue = dict(prompt=q["prompt"], promptVersion=VERSION, freeResponse=True,
               options=[f"{letter}) {q['options'][letter]}" for letter in "ABCD"],
               action_index=i * 2 + 1, sourceRef=q["source_ref"], revealTarget=target)
    key = dict(correct=q["correct"], feedback=deepcopy(q["feedback"]))
    rendered, script, cue = _insert(spec, context, i, cue)
    return rendered, script, cue, key


def _insert(spec, context, index, cue):
    spec, context = deepcopy(spec), deepcopy(context)
    unit = context["teacher_script"][index]
    context["teacher_script"].insert(index, dict(unit, text=cue["prompt"]))
    spec["steps"].insert(index, dict(speech_index=index, phase="predict", actions=[]))
    for i, item in enumerate(spec["steps"]):
        item["speech_index"] = i
    spec["steps"][index + 1]["phase"] = "reveal"
    return spec, context, cue
