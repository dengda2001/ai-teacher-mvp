"""Private, non-assessed presentation state for signed classroom rehearsals."""
import re
import secrets

from app.openmaic_cue import cue_for
from app import openmaic_source_choice as choice

BOARD_VERSION = "heat-4ohm-board-v1"
CHOICES = {
    "A) same": ("Resistance stays fixed, but does the voltage stay fixed too? Compare the voltmeter readings.", "#volts"),
    "B) 2 times": ("You tracked the current. In P = VI, check how voltage changes with it.", "#volts"),
    "C) 4 times": ("Test your prediction with resistance and time fixed. Which two factors in power change together?", "#meters"),
    "D) 8 times": ("Count the changing factors. Resistance and time stay fixed. Look for a third changing factor in the readings.", "#meters"),
}
TTL_MS = 5 * 60 * 1000
EXPECTED = {"prediction": "free", "slider": "slider", "interrupt": "resume", "pause": "resume"}
INVALID = "bridge_invalid_response"
ORDER = "bridge_out_of_order"
REFERENCE = "Start with the first reading. At 1 A the heater transfers 4 J each second. How much in ten seconds?"


def _prediction(text):
    """Select a teaching prompt only when a prediction can be distinguished from a question."""
    words = text.casefold().strip()
    if (not words or "?" in words or "？" in words
            or re.search(r"^(?:is|does|will|would|why|what|how|can|could)\b|吗|是不是|为什么", words)
            or re.search(r"don.t know|no idea|not sure|unsure|不懂|不知道|不会|不确定|不是|\bnot\b", words)):
        return False, REFERENCE, "#reference-line"
    twice = words == "2" or re.search(r"\b(?:twice|double[sd]?|two times|2\s*(?:times|x)|80\s*j)\b|两倍|二倍|2倍|2\s*×", words)
    four = words == "4" or re.search(r"\b(?:four times|quadruple[sd]?|4\s*(?:times|x)|160\s*j)\b|四倍|4倍|4\s*×", words)
    if bool(twice) == bool(four):
        return False, REFERENCE, "#reference-line"
    if twice:
        return True, ("You tracked the doubling of current. What happens to voltage across the same resistor? "
                      "Use P = VI and look for both factors that double."), "#volts"
    if re.search(r"guess|maybe|猜|可能", words):
        return True, "Test that guess. What stays fixed, and what would halving the current do to the heat?", "#meters"
    return True, "Which two quantities must stay fixed? With those fixed, predict the heat if current halves.", "#meters"


def _new_wait(room, scene, index, reason, anchor, now):
    return dict(lessonSessionId=room.binding["lesson_id"], sceneId=scene, action_index=index,
                anchorId=anchor, waitReason=reason, expectedInput=EXPECTED[reason],
                expiresAt=now + TTL_MS, resumeToken=secrets.token_urlsafe(24))


def handle_branch(room, message):
    """Validate before committing. Rejects consume neither event sequence nor token."""
    state, payload = room.state, message["payload"]
    if state["gate"]["locked"] or state["in_progress_turn_id"]:
        return "bridge_gate_required"
    maths = room.binding["course_id"] == "maths_circles" and any(
        p.get("board", {}).get("component") == "guided-board" for p in room.plan_by_scene.values())
    has_choice = any(p.get("cue_user", {}).get("promptVersion") == choice.VERSION
                     for p in room.plan_by_scene.values())
    if (message["actor"]["role"] != "student" or not room.binding.get("assignment_revision")
            or (not has_choice and not maths and room.binding["course_id"] != "physics_heat")):
        return "bridge_identity_mismatch"
    scene, index = payload.get("scene_id"), payload.get("action_index")
    plan = room.plan_by_scene.get(str(scene))
    cursor = max(state["breakpoints"].values(), key=lambda b: b["updated_seq"], default={})
    if (not plan or scene != message["binding"]["scene_id"] or scene != cursor.get("scene_id")
            or type(index) is not int or index != message["binding"]["action_index"]
            or not 0 <= index < len(plan["scene"]["actions"])):
        return ORDER
    cue = cue_for(room.binding, plan)
    board = cue and cue["promptVersion"] == BOARD_VERSION and cue["options"] == list(CHOICES)
    prediction = cue and cue["promptVersion"] == choice.VERSION
    focus = prediction or (not maths and cue and (board or cue["promptVersion"] == "heat-4ohm-v2"))
    source, text = payload.get("source"), payload.get("text", "")
    if not isinstance(text, str) or len(text) > 500 or not isinstance(source, str):
        return INVALID
    wait = state["waitState"]
    reason = wait and wait["waitReason"]
    now = room.snapshot["server_time_ms"]
    if wait:
        if scene != wait["sceneId"] or index != wait["action_index"] or payload.get("resumeToken") != wait["resumeToken"]:
            return "bridge_version_mismatch"
        if now >= wait["expiresAt"] and source != "reconnect":
            return "bridge_token_expired"
    elif payload.get("resumeToken"):
        return "bridge_version_mismatch"

    previous = state["branch"] or dict(draft="", current_a=1, showComparison=False, disconnected=False,
                                       text="", highlight="", completed=False)
    branch = dict(previous, source=source, seq=message["classroom_seq"])
    parent = state["branch_parent"]
    if previous["disconnected"] and source not in ("refresh", "reconnect"):
        return ORDER
    if source == "wait":
        answered = cue["interactionId"] in branch.get("answeredChoices", []) if prediction else branch["completed"]
        if wait or not focus or index != cue["action_index"] or index != cursor["action_index"] or answered:
            return ORDER
        wait = _new_wait(room, scene, index, "prediction", cue["anchorId"], now)
        if board or prediction:
            wait["expectedInput"] = "quick"
        branch.update(text=cue["prompt"], highlight=cue["anchorId"])
    elif source in ("quick", "draft", "free"):
        if reason != "prediction" or not focus:
            return ORDER
        if (board or prediction) and source != "quick":
            return INVALID
        if source == "quick":
            if text not in cue["options"]:
                return INVALID
            if prediction:
                key = plan.get("prediction_key")
                if "sourceRef" in cue and key is None:
                    return INVALID
                reply = key["feedback"][text[0]] if key else choice.feedback(cue, text[0])
                has_experiment = any(p.get("cue_user", {}).get("promptVersion") in (BOARD_VERSION, "heat-4ohm-v2")
                                     for p in room.plan_by_scene.values())
                branch.update(text=reply, feedback=reply, prediction=text,
                              correctOption=key["correct"] if key else "C",
                              answeredChoices=[*branch.get("answeredChoices", []), cue["interactionId"]],
                              completed=branch["completed"] or not has_experiment)
                wait = _new_wait(room, scene, index, "pause", cue["anchorId"], now)
            elif board:
                reply, highlight = CHOICES[text]
                branch.update(text=reply, prediction=text, correctOption="C", highlight=highlight, showComparison=True, draft="")
                wait = _new_wait(room, scene, index, "slider", "#current-slider", now)
            else:
                branch.update(text=REFERENCE, highlight="#reference-line")
        elif source == "draft":
            branch.update(draft=text)
        else:
            if not text.strip():
                return INVALID
            predicted, reply, highlight = _prediction(text)
            branch.update(text=reply, draft=text, highlight=highlight)
            if predicted:
                branch.update(showComparison=True, draft="")
                wait = _new_wait(room, scene, index, "slider", "#current-slider", now)
    elif source == "slider":
        current = payload.get("current_a")
        if not focus or not branch["showComparison"] or reason not in (None, "slider"):
            return ORDER
        if type(current) not in (int, float) or current not in (1, 1.5, 2):
            return INVALID
        ratio = current ** 2
        branch.update(current_a=current, completed=True, highlight="#meters",
                      text=f"At {current:g} A the power is {4*ratio:g} W. In 10 s that gives {40*ratio:g} J, "
                           f"{ratio:g} times the 40 J reference because power scales with current squared.")
        wait = None
    elif source in ("pause", "interrupt"):
        if reason == "interrupt" or (source == "pause" and wait) or (source == "interrupt" and not text.strip()):
            return ORDER
        parent = wait
        wait = _new_wait(room, scene, index, source, parent["anchorId"] if parent else f"{scene}:{index}", now)
        if source == "pause":
            branch.update(text="Paused. Resume when ready.")
        elif maths or prediction or (has_choice and not cue):
            branch.update(text="Keep your question for discussion. We will resume at this step.")
        elif re.search(r"resistan|resistor|电阻", text, re.I):
            branch.update(text="Our ideal resistor stays at 4 Ω. In a real metal, heating usually increases resistance. "
                               "We keep it fixed here to isolate the effect of current.")
        else:
            branch.update(text="Let's keep that question for discussion. For this comparison, hold resistance and time fixed.")
    elif source == "resume":
        if reason not in ("interrupt", "pause"):
            return ORDER
        wait, parent = parent, None
        if prediction or (has_choice and not cue):
            if wait and wait["waitReason"] == "prediction":
                branch.update(text=cue["prompt"])
            elif wait and branch.get("feedback"):
                branch.update(text=branch["feedback"])
            else:
                branch.update(text="接着看图。", feedback="")
        else:
            branch.update(text="Back to the diagram." if maths else "Back to the comparison. Keep the resistance and time fixed as you follow the current.")
    elif source == "skip":
        if prediction or reason not in ("prediction", "slider"):
            return ORDER
        wait = None
        branch.update(completed=True, text="We'll leave this optional comparison here and continue.")
    elif source in ("disconnect", "refresh", "reconnect", "timeout"):
        if not wait:
            return ORDER
        if source == "disconnect":
            branch.update(disconnected=True)
        elif source == "reconnect":
            branch.update(disconnected=False)
            if now >= wait["expiresAt"]:
                wait = dict(_new_wait(room, scene, index, reason, wait["anchorId"], now),
                            expectedInput=wait["expectedInput"])
        elif source == "timeout":
            if not prediction:
                branch.update(text=REFERENCE if reason == "prediction" else "Take your time. Your place is saved.")
    else:
        return INVALID

    if source in ("pause", "interrupt"):
        cursor.update(action_index=index, updated_seq=branch["seq"], paused_reason=source)
    if source == "slider":
        state["widget_state"]["current_a"] = branch["current_a"]
    state.update(waitState=wait, branch=branch, branch_parent=parent)
    state["audit"].append(dict(seq=branch["seq"], scene_id=scene, action_index=index, source=source,
                               waitReason=wait and wait["waitReason"], highlight=branch["highlight"],
                               current_a=branch["current_a"], response=branch["text"]))
    return None
