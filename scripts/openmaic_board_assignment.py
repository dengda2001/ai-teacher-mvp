"""Disposable assigned candidate. Compile before authoring review and export hashing."""
from copy import deepcopy

from app import openmaic_guided_board as guided
from app.openmaic_branch import BOARD_VERSION, CHOICES
from app.openmaic_scenes import generate_scene_plans, validate_scene_plan
from scripts.openmaic_focus import FocusRollout, experiment

BOARD_ID = "heat:board:power"


def heat_board(kp):
    if kp["target"] != "heat" or len(kp["segments"]) != 2:
        raise ValueError("expected the two original heat anchors")
    experiment(kp)
    intro, simulation = kp["segments"]
    spec = guided.load_spec(guided.DEFAULT_SPEC)
    if spec["kp_id"] != kp["target"] or spec.pop("question")["options"] != list(CHOICES):
        raise ValueError("review changed heat board")
    lines = {line["id"]: line for line in spec["lines"]}
    spec.update(title="Current and heating power", intro="Follow the energy through the element.",
                lines=[lines[k] for k in ("power", "ohm", "sub", "note")])
    lines["note"]["parts"] = ["Compare the same resistor over the same time."]
    spec["steps"] = [
        dict(type="speech", text="Why does the element get hotter? Start with energy transferred each second."),
        dict(type="reveal", target="power"),
        dict(type="speech", text="Voltage tells us the energy per coulomb. Current counts coulombs per second. Their product gives power."),
        dict(type="reveal", target="ohm"),
        dict(type="speech", text="For an ohmic element, resistance tells us how much voltage we need for each ampere."),
        dict(type="focus", target="power:2"),
        dict(type="speech", text="Replace this voltage by current times resistance. Keep the other current factor."),
        dict(type="reveal", target="sub"),
        dict(type="speech", text="One current factor comes from the voltage and one from the flow of charge."),
        dict(type="focus", target="sub:4"),
        dict(type="speech", text="Collect the two current factors into a square. Resistance occurs only once."),
        dict(type="reveal", target="note"),
        dict(type="speech", text="At the same current, a higher resistance transfers more energy each second. Now keep resistance and time fixed and vary current."),
    ]
    compiled = guided.build_plan({"scene": {"stageId": "candidate"}}, spec)
    board = deepcopy(intro)
    board.update(segment_id=BOARD_ID, title=spec["title"], text=spec["intro"], sceneType="interactive",
                 board=compiled["board"], interactive=dict(
                     compiled["evidence"]["action"], html=compiled["scene"]["content"]["html"],
                     actions=compiled["scene"]["actions"], widgetConfig={"type": "diagram"}))
    kp["segments"].insert(1, board)
    for order, segment in enumerate(kp["segments"], 1):
        segment["order"] = order
    simulation["interactive"]["actions"][7]["text"] = simulation["predictionPrompt"]["prompt"] = (
        "Keep resistance at 4 Ω and time at 10 seconds. When current doubles from 1 A to 2 A, "
        "how does the heat transferred compare with 40 J?")


class BoardRollout(FocusRollout):
    @staticmethod
    def _build(job, revision, text):
        kp, segment = job["kp"], job["segment"]
        if kp["target"] == "circles" or segment["segment_id"] == BOARD_ID:
            plans = generate_scene_plans(kp, revision=revision)["plans"]
            if kp["target"] == "circles":
                from scripts.openmaic_sector_board import decorate
                plans = decorate(plans)
            plan = next(p for p in plans if p["segment_id"] == segment["segment_id"])
            if segment["segment_id"] == BOARD_ID:
                plan.update(role="board", board=segment["board"])
                plan["board"].update(review="pending", preview_only=True, anchorId=BOARD_ID)
        else:
            plan = FocusRollout._build(job, revision, text)
            if "cue_user" in plan:
                plan["cue_user"].update(promptVersion=BOARD_VERSION, options=list(CHOICES),
                                        prompt=segment["predictionPrompt"]["prompt"])
        if errors := validate_scene_plan(plan):
            raise ValueError(str(errors))
        return plan
