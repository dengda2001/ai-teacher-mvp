"""Private, non-assessed cue_user state. Shared plans contain prompts only."""
import hashlib
import json


def cue_for(binding, plan):
    spec = plan.get("cue_user")
    if not spec:
        return None
    options = spec.get("options")
    if (not isinstance(options, list) or not 2 <= len(options) <= 4
            or not all(isinstance(label, str) and label.strip() and len(label) <= 60 for label in options)
            or len({label.strip() for label in options}) != len(options) or spec.get("freeResponse") is not True
            or type(spec.get("action_index")) is not int
            or not 0 <= spec["action_index"] < len(plan["scene"]["actions"])
            or plan["scene"]["actions"][spec["action_index"]]["type"] != "speech"
            or spec.get("anchorId") not in plan["evidence"]["action"]["targets"]
            or not all(isinstance(spec.get(k), str) and spec[k].strip() for k in ("promptVersion", "prompt"))):
        raise ValueError("invalid cue_user")
    seed = json.dumps([binding, plan["scene"]["id"], spec], sort_keys=True)
    return dict(spec, lessonSessionId=binding["lesson_id"], sceneId=plan["scene"]["id"],
                interactionId=hashlib.sha256(seed.encode()).hexdigest())


def check_cue(room, binding, payload):
    plan = room.plan_by_scene.get(binding["scene_id"])
    cue = cue_for(room.binding, plan) if plan else None
    if not cue or type(payload.get("action_index")) is not int or any(payload.get(k) != cue[k] for k in
                      ("lessonSessionId", "sceneId", "anchorId", "interactionId", "promptVersion", "action_index")):
        return "bridge_version_mismatch"
    cursor = max(room.state["breakpoints"].values(), key=lambda b: b["updated_seq"], default={})
    if (cursor.get("scene_id") != cue["sceneId"] or cursor.get("action_index") != cue["action_index"]
            or binding["action_index"] != cue["action_index"]):
        return "bridge_out_of_order"
    source, text = payload.get("source"), payload.get("text")
    if (source not in ("quick", "free", "draft", "skip") or not isinstance(text, str) or len(text) > 500
            or source == "quick" and text not in cue["options"]
            or source == "free" and not text.strip() or source == "skip" and text):
        return "bridge_invalid_response"
    previous = room.state.get("cues", {}).get(cue["interactionId"], {})
    if previous.get("closed") and (source, text) != (previous["source"], previous["text"]):
        return "bridge_interaction_conflict"


def record_cue(state, payload, seq):
    key = payload["interactionId"]
    entry = state.setdefault("cues", {}).setdefault(key, {"draft": ""})
    if entry.get("closed"):
        return True
    source = payload["source"]
    if source in ("free", "draft"):
        entry["draft"] = payload["text"]
    entry.update(source=source, text=payload["text"], closed=source != "draft", seq=seq)
    return False
