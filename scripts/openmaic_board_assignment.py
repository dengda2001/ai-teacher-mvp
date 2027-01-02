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
        visual = segment.get("board", {}).get("component") == "visual-plan"
        if visual or kp["target"] == "circles" or segment["segment_id"] == BOARD_ID:
            plans = generate_scene_plans(kp, revision=revision)["plans"]
            if kp["target"] == "circles" and not visual:
                from scripts.openmaic_sector_board import decorate
                plans = decorate([p for p in plans if p["segment_id"] != "circles:visual:sync"])
            plan = next(p for p in plans if p["segment_id"] == segment["segment_id"])
            if visual or segment["segment_id"] == BOARD_ID:
                plan.update(role="board", board=segment["board"])
                if visual and "cue_user" in segment:
                    plan["cue_user"] = segment["cue_user"]
                    if "prediction_key" in segment:
                        plan["prediction_key"] = segment["prediction_key"]
                plan["board"].update(review="pending", preview_only=True, anchorId=segment["segment_id"])
        else:
            plan = FocusRollout._build(job, revision, text)
            if "cue_user" in plan:
                plan["cue_user"].update(promptVersion=BOARD_VERSION, options=list(CHOICES),
                                        prompt=segment["predictionPrompt"]["prompt"])
        if errors := validate_scene_plan(plan):
            raise ValueError(str(errors))
        return plan


def add_visual(kp):
    """Add a non-assessed, source-bound drawing without replacing either native board."""
    from app import openmaic_svg, openmaic_visual_plan

    target = kp["target"]
    segment = deepcopy(kp["segments"][0])
    if target == "heat":
        title = "电流与能量传递"
        units = ["先看中间的电阻，电流通过它时，电能会转化为内能。",
                 "沿箭头观察电流的方向。想一想，每秒通过电阻的电荷量由什么决定？",
                 "注意电阻两端的电压，它表示每单位电荷转移的能量。"]
        objects = [dict(type="rect", x=340, y=250, width=320, height=100),
                   dict(type="arrow", x1=110, y1=300, x2=340, y2=300),
                   dict(type="line", x1=660, y1=300, x2=890, y2=300)]
        labels = ["电阻", "电流 I", "两端电压 V"]
        points = [(465, 300), (130, 245), (410, 425)]
    elif target == "circles":
        title = "沿扇形边界走一圈"
        units = ["从圆心出发，沿着第一条半径向右，一直走到圆周上。",
                 "接下来沿着圆弧向下走。注意，这一段是弯曲的。",
                 "最后沿着另一条半径回到圆心。你能指出扇形的两条直边吗？"]
        objects = [dict(type="line", x1=350, y1=300, x2=600, y2=300),
                   dict(type="arc", cx=350, cy=300, r=250, start=0, end=90),
                   dict(type="line", x1=350, y1=550, x2=350, y2=300)]
        labels = ["半径", "圆弧", "半径"]
        points = [(440, 260), (630, 430), (230, 430)]
    else:
        raise ValueError("unsupported drawing")
    selector = "#" + target
    context = dict(kp=dict(target=target), source_sha=kp["source"]["sha256"], language="zh",
                   source_quotes=[dict(selector=selector, text=segment["text"][:8000])],
                   teacher_script=[dict(text=t) for t in units])
    steps = []
    for i, (shape, label, (x, y)) in enumerate(zip(objects[:], labels, points, strict=True)):
        shape.update(role="given", id=f"edge{i}")
        objects.append(dict(role="given", id=f"label{i}", type="text", text=label, x=x, y=y))
        steps.append(dict(speech_index=i, phase="explain", actions=[
            dict(type="draw", target=f"edge{i}"), dict(type="show", target=f"label{i}")]))
    spec = dict(schema=openmaic_visual_plan.SCHEMA, kp_id=target, source_refs=[selector],
                mode="drawing", reason=title, objects=objects, steps=steps)
    compiled = openmaic_svg.build_plan(dict(role="intro", kp_id=target,
                                           scene=dict(stageId=target, title=title)), spec, context)
    segment.update(segment_id=target + ":visual:sync", title=title, text=units[0], sceneType="interactive",
                   board=compiled["board"], interactive=dict(
                       compiled["evidence"]["action"], html=compiled["scene"]["content"]["html"],
                       actions=compiled["scene"]["actions"], widgetConfig={"type": "diagram"}))
    kp["segments"].insert(1, segment)
    for order, item in enumerate(kp["segments"], 1):
        item["order"] = order
