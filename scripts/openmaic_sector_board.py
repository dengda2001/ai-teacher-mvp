"""Guide the circles chapter in an isolated rehearsal."""
from copy import deepcopy
from hashlib import sha256
import re

from app import openmaic_guided_board as guided
from app import openmaic_scenes as scenes
from app.openmaic_slide import compose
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
    plan["title"] = scene["title"] = spec["title"]
    for other in result:
        if other is not plan:
            present(other)
    return result


# Preserve the original four native targets and their playback order.
SLIDES = {
    "rel_circle_parts": ("comparison", (
        ("沿着边界走一圈", "想象一张圆饼。切下两块都有弧边的饼，光看弯的那一边，能分出它们吗？"),
        ("扇形　两条半径和一段弧", "从圆心出发，沿半径走到圆周，顺着弧走一段，再沿另一条半径回到圆心。"),
        ("弓形　一条弦和一段弧", "换一种走法。走完弧，直接拉一根直线回到起点。这条连接弧两端的线段叫弦。"),
        ("哪一种走法要经过圆心？", "试着用手指比画一遍。判断时数一数直边有几条，别只看弧有多长。"),
    )),
    "rel_circle_measures": ("comparison", (
        ("把圆放大一倍", "把圆形照片的宽和高都拉到原来的两倍。沿边贴的丝带和铺满照片的纸，会增加得一样快吗？"),
        ("直径 d = 2r　　周长 C = πd", "横穿圆心能排下两条半径。周长总是直径的派倍，所以直径翻倍，丝带长度也跟着翻倍。"),
        ("面积 A = πr²", "把半径换成两倍，平方里就有两个二相乘。纸要同时铺满横向和纵向，面积变成四倍。"),
        ("用厘米，还是平方厘米？", "想想你量的是边还是面。单位也能帮你检查，刚才有没有漏掉一个倍数。"),
    )),
    "rel_triangle_area": ("derivation", (
        ("从扇形里找三角形", "连接弧的两个端点。现在只看圆心和这两个端点围成的三角形，哪两条边一定相等？"),
        ("底 a　　高 h = b sin θ", "选一条边作底。从对面的顶点向底边所在的直线作垂线，另一条斜边只有垂直方向的那一部分才是高。"),
        ("三角形面积 = ½ab sin θ", "把这个高代进底乘高的一半。只有夹角是直角时，才能直接把另一条边当高。"),
        ("当 a 和 b 都是半径呢？", "把两个边长都换成半径，看看平方从哪里来。夹角变小时，高还会保持不变吗？"),
    )),
    "rel_radian_conversion": ("comparison", (
        ("同一次转动，两种刻度", "半圈可以说成一百八十度，也可以说成派弧度。换了刻度，指针走过的路并没有变。"),
        ("180° ↔ π　　60° ↔ π/3", "六十度是半圈的三分之一，所以弧度数也取派的三分之一。换算时要乘派，再除以一百八十。"),
        ("弧度制　s = rθ　　A = ½r²θ", "弧度数就是弧长除以半径。乘回半径就得到弧长，再乘半径的一半，就是扇形面积。"),
        ("能把 60 直接代入吗？", "先辨认角度的单位。把六十当成弧度，得到的弧比整圈还长，这就说明刻度用错了。"),
    )),
    "rel_segment_difference": ("question", (
        ("找出弦外的那一小块", "想象把一个小于半圆的扇形沿弦剪开。靠近圆心的那块有几条直边？"),
        ("靠圆心　△OPQ", "两条半径和新剪出的直边围成三角形。这里的直边连接两个弧端点，正是弦。"),
        ("靠圆弧　小弓形", "另一块只剩一条直边和一段弧。两块拼起来刚好还原扇形，既不重叠也没有空隙。"),
        ("要留下弓形，该减去哪一块？", "先确定整块是谁，再决定拿走谁。如果从整圆开始减，想想会多留下哪些地方。"),
    )),
    "rel_sector_region": ("concept", (
        ("先量完整的扇形", "让手指从圆心沿着一条半径走出去。到达弧的起点后，先别沿弦抄近路。"),
        ("O → P　沿弧到 Q　再回 O", "顺着弯边走到另一个端点，再直走回圆心。这样围住的区域包含弦两侧的部分。"),
        ("扇形面积 = θ / 360° × πr²", "圆心角占整圈几分之几，就取整圆面积的几分之几。这里量的是整片区域，要用半径的平方。"),
        ("弦 PQ 在这条路线里吗？", "再走一遍边界。如果经过了弦，你围出来的是整块扇形，还是其中一部分？"),
    )),
    "rel_subtract_triangle": ("derivation", (
        ("拿掉靠圆心的三角形", "先在脑中用一张三角形纸片盖住圆心这一侧。露在外面的弯边有没有变短？"),
        ("△OPQ　两边都是 r", "圆心到两个端点的距离相等。选其中一条作底，另一条要取垂直分量才能当高。"),
        ("盖住的面积 = ½r² sin θ", "两个半径相乘给出平方，正弦负责把斜边换成高。这一项量的是纸片，不是剩下的区域。"),
        ("移走纸片后，边界还剩什么？", "沿着剩下的区域摸一圈。两条半径都随纸片拿走了，连接弧两端的是哪条直边？"),
    )),
    "rel_segment_area": ("derivation", (
        ("小弓形的面积", "把前面两次测量合起来。要留下弧和弦之间的部分，先写整块，再扣掉靠圆心的部分。"),
        ("0° < θ ≤ 180°　　角度制", "先检查圆心角的范围。计算器也要调到角度模式，否则三角形的高就会算错。"),
        ("(θ/360°)πr² − ½r²sin θ", "左边取整圆的一部分，右边扣掉三角形。两项都带半径的平方，单位才配得上面积。"),
        ("用 180° 检查结果", "当两条半径排成一条直线，三角形的高变成零。这时算出的弓形面积应该正好等于半圆面积。"),
    )),
}


def present(plan):
    scene = plan["scene"]
    relation = plan["evidence"]["relations"][0]["id"]
    if relation == "rel_sector_arc_length":
        plan["display_prompt"] = "半径为 6 厘米，圆心角为 60°，弧长是多少？"
        title = "转动半径，观察弧长"
        cues = (
            "先固定半径，只改变角度。猜一猜，转过的角度越大，指针尖端走过的路会怎样变化？",
            "只改变圆心角", "看角度滑块。六十度要转几次才满一圈？这能帮我们判断弧长占周长的比例。",
            "半径 6 厘米，圆心角 60°", "弧长只量弯边",
            "半径是六厘米，绕一整圈就有十二派厘米。这里该把整圈平均分成几段？",
            "用整圈的比例求弧长", "先看圆心角占整圈的比例",
            "六次正好转满一圈，所以取周长的六分之一，得到两派厘米。试试把角度翻倍，看看读数怎样变。",
        )
        for action, cue in zip(scene["actions"], cues, strict=True):
            action["text" if action["type"] == "speech" else "content"] = cue
    else:
        layout, rows = SLIDES[relation]
        title = rows[0][0]
        canvas = scene["content"]["canvas"]
        ids = [el["id"] for el in canvas["elements"] if el["type"] == "text"]
        image = next((el for el in canvas["elements"] if el["type"] == "image"), None)
        blocks = [(label, "") for label, _ in rows]
        canvas["elements"] = compose(ids, blocks, layout=layout, image=image,
                                     reveal=(2,) if layout == "derivation" else ())
        for (_, speech), voice in zip(rows, scene["actions"][1::2], strict=True):
            voice["text"] = speech
    plan["title"] = scene["title"] = title
    if scenes.validate_scene_plan(plan):
        raise ValueError("invalid_circle_presentation")
