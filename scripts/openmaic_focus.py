"""Opt-in two-scene physics rehearsal, derived without writing to the revised chapter."""
import json
from pathlib import Path

from app.openmaic_rollout import Rollout
from app.openmaic_slide import reflow_intro
from app.openmaic_scenes import generate_scene_plans, validate_scene_plan

PROMPT = "Double the current from 1 A to 2 A. How much heat will the same resistor transfer in 10 seconds?"


def experiment(kp):
    segment = kp["segments"][1]
    segment["relations"][0].update(observable="1 A: 4 W, 40 J. 2 A: 16 W, 160 J.",
                                   check="Compare with R = 4 Ω and t = 10 s fixed.")
    segment["predictionPrompt"]["prompt"] = PROMPT
    segment["predictionPrompt"]["expected"] = "Four times as much heat at fixed resistance and duration."
    segment["feedbackRule"] = "Compare the two readings at fixed resistance and duration."
    segment["interactive"] = dict(
        widgetType="simulation", html=Path(__file__).with_name("openmaic_heat.html").read_text(),
        targets=["#current-slider", "#circuit", "#lattice", "#meters", "#volts", "#reference-line", "#reason"],
        hiddenTargets=["#lattice"],
        variables=[dict(name="current_a", min=1, max=2, step=.5, default=1, unit="A")],
        constraints=[dict(id="ideal", rule="R = 4 Ω, t = 10 s", description="Fixed resistance and duration")],
        actions=[
            dict(type="widget_highlight", target="#circuit"),
            dict(type="speech", text="Follow the loop. Charge passes through the lead and the element at the same rate."),
            dict(type="widget_reveal", target="#lattice"),
            dict(type="speech", text="Zoom in. The field gives energy to electrons. They pass energy to the metal lattice."),
            dict(type="widget_highlight", target="#meters"),
            dict(type="speech", text="Now take one ideal four ohm resistor. At one ampere it transfers four joules each second. In ten seconds that makes forty joules."),
            dict(type="widget_highlight", target="#reference-line"),
            dict(type="speech", text=PROMPT),
            dict(type="widget_highlight", target="#current-slider"),
            dict(type="speech", text="Try the slider. Keep the time and resistance fixed and compare with the dashed line."),
        ])


class FocusRollout(Rollout):
    @staticmethod
    def _build(job, revision, text):
        kp = job["kp"]
        if kp["target"] != "heat":
            return Rollout._build(job, revision, text)
        plans = generate_scene_plans(kp, revision=revision)["plans"]
        plan = next(p for p in plans if p["segment_id"] == job["segment"]["segment_id"])
        path = Path(__file__).resolve().parents[1] / "data/openmaic.local/maic15-revised/preview.json"
        course, = json.loads(path.read_text())["courses"]
        intro = course["plans"][0]
        if intro["kp_id"] != "heat" or intro["role"] != "intro" or course["report"]["edited_targets"] != ["heat"]:
            raise ValueError("revised heat introduction required")
        plan["parent_version"] = course["course_version"]
        if plan["scene"]["type"] == "slide":
            plan["scene"].update(content=intro["scene"]["content"], actions=intro["scene"]["actions"])
            reflow_intro(plan["scene"])
            plan["evidence"]["action"].update(targets=intro["evidence"]["action"]["targets"], visual_actions=1)
        else:
            plan["cue_user"] = dict(anchorId="#reference-line", promptVersion="heat-4ohm-v2", action_index=7,
                                    prompt=PROMPT, options=["Compare the power readings", "Use the 40 J reference", "Keep time fixed"],
                                    freeResponse=True)
        if errors := validate_scene_plan(plan):
            raise ValueError(str(errors))
        return plan


def chapter(local):
    """Rebuild a standalone review copy. Keep the signed two-segment assignment separate."""
    from scripts.openmaic_pilot import finish, save
    from scripts.openmaic_preview import course_input

    document = json.loads((local / "maic15-revised/preview.json").read_text())
    course, = document["courses"]
    previous = course["course_version"]
    plans = course["plans"]
    if len(plans) != 29 or [(p["kp_id"], p["role"]) for p in plans[:4]] != [
            ("heat", role) for role in ("intro", "simulation", "reading", "practice")]:
        raise ValueError("recheck revised heat anchors")
    kp = course_input("physics_heat")
    experiment(kp)
    focused = FocusRollout._build({"kp": kp, "segment": kp["segments"][1]}, 1, "")
    reflow_intro(plans[0]["scene"])
    simulation = plans[1]
    simulation["scene"].update(content=focused["scene"]["content"], actions=focused["scene"]["actions"])
    simulation.update(cue_user=focused["cue_user"], evidence=focused["evidence"])
    # Use only the New Book source anchors in the full chapter.
    simulation["evidence"]["sourceRefs"] = simulation["anchors"]
    first = next(a for a in plans[3]["scene"]["actions"] if a["type"] == "speech")
    first["text"] = ("Now switch to the textbook heater. Its resistance is twenty ohms, and its current is "
                     "two amperes. That gives forty volts and eighty watts.")
    record = course["teacher_script"]["heat"]
    for key, speech in (("speech_units", True), ("visual_actions", False)):
        record[key] = [dict(scene=plan["role"], index=i,
                            **{k: v for k, v in a.items() if k != "id" and (not speech or k != "type")})
                       for plan in plans[:4] for i, a in enumerate(plan["scene"]["actions"])
                       if (a["type"] == "speech") == speech]
    finish(course, {})
    course["report"].update(version=course["course_version"], parent_version=previous,
                            review_required=["schematic circuit and lattice", "4 ohm ideal resistor comparison"])
    out = local / "maic15-focus"
    out.mkdir(mode=0o700, exist_ok=True)
    save(out / "preview.json", document)
    print(out / "preview.json", len(plans), course["course_version"])


if __name__ == "__main__":
    chapter(Path(__file__).resolve().parents[1] / "data/openmaic.local")
