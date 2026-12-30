"""MAIC15 local previews. Run offline first, then explicitly request generate."""
import argparse
from contextlib import closing
from uuid import uuid4
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
from tempfile import NamedTemporaryFile

import httpx

from api.config import load_env_file
from app import openmaic_conversion as conversion
from app import openmaic_teacher_script as teacher_script
from app.openmaic_new_book import NewBook, _json, _preview, _sha
from llm.pricing import canonical_model, compute_cost_rmb

LOCAL = Path(__file__).resolve().parents[1] / "data/openmaic.local"
COURSES = {
    "physics_heat": ("Heating effect of an electric current",
                     "ch23_heating_effect_of_an_electric_current.html",
                     "eaf09806cfaf05ddffe40ac20adfd039865a684b7d9b7721399377322c18592f", 10),
    "maths_circles": ("Length, area and volume", "Maths/3. length_area_volume.html",
                      "1c25e4d55f3acecfa628a0f724c9d41fe430d6afae9dab771bad5b956ffca241", 12),
    "chem_equilibrium": ("Chemical equilibrium", "Chem/chemical_equilibrium.html",
                         "f5cf52b0084eb6c9730a79531e429dba75e441862bb1bc8e69bbcc4dca72795a", 8),
}
# Only short, individually selected public excerpts may leave the machine.
EXCERPTS = {
    "physics_heat": {
        "heat": "Current transfers energy to a conductor.",
        "filament": "Temperature changes the resistance of a metal filament.",
        "grid": "Compare supplies that transmit the same power.",
        "home": "Each protected branch supplies a group of appliances.",
        "earth": "A protective earth helps fault protection disconnect the supply.",
        "fuse": "Too much current can overheat a cable.",
        "rcd": "Compare the current that leaves with the current that returns.",
        "energy": "An electricity meter records energy use.",
        "water": "Compare the heat gained by water with the electrical input.",
        "formula-sheet": "Select the formula that matches the known quantities.",
    },
    "maths_circles": {
        "overview": "This chapter uses arithmetic, powers and roots",
        "units": "Decide what you are measuring before choosing a formula.",
        "length-area": "Use a perpendicular height, and trace only the outside boundary.",
        "circles": "Separate a radius, an arc, a sector and a segment.",
        "trapezoids": "Approximate a curved boundary by a row of straight-sided strips.",
        "solids": "The inside gives volume. The exposed boundary gives surface area.",
        "studio": "3D shape studio",
        "nets": "Unfold the boundary. Separate the volumes. Count each exposed surface once.",
        "cuts": "Use a cross-section to turn a difficult solid into manageable pieces.",
        "review": "Chapter review",
    },
    "chem_equilibrium": {
        "overview": "Five outcomes. One connected idea.",
        "equilibrium": "At chemical equilibrium, the forward and reverse reactions continue at equal rates.",
        "kc": "Kc is the equilibrium constant.",
        "calculations": "Make the calculation make sense.",
        "shifts": "Disturb the mixture. Predict the response.",
        "investigation": "Explain the experiment clearly, then compare what you observe with the equilibrium theory.",
    },
}


def snapshot(conn, course):
    _, path, digest, _ = COURSES[course]
    if _preview(path):
        raise ValueError("preview_only")
    source = NewBook._snapshot(conn, NewBook._revision(path, digest))
    if not source or source["path"] != path or source["sha256"] != digest or source["report"]["blockers"]:
        raise ValueError("source_blocked")
    return source


def project(source, nodes):
    """Discard unsupported controls/assets only in this disposable rendering DOM."""
    omitted = []
    for item in source["items"]:
        if item["kind"] != "image":
            continue
        node = nodes[item["anchor"]]
        try:
            conversion._asset(node, item, source["html"], None)
        except ValueError:
            omitted.append(dict(anchor=node.path, tag=node.tag))
            node.attrs["hidden"] = ""
    for node in nodes.values():
        if node.tag == "input" and node.get("type") == "range" and node.get("id") not in conversion.LAB_IDS:
            omitted.append(dict(anchor=node.path, tag="range"))
            node.attrs["hidden"] = ""
    return omitted


def compile_course(source, course, *, lesson=None, split_practice=False):
    nodes = conversion._verified_nodes(source)
    omitted = project(source, nodes)
    title, _, _, count = COURSES[course]
    sections = [i for i in source["items"] if nodes[i["anchor"]].tag == "section"]
    if len(sections) != count:
        raise ValueError("section_drift")
    plans, cues, controls = [], {}, []
    for section in sections:
        target = nodes[section["anchor"]].get("id")
        view = source
        # The chemistry review is inventoried as practice, not a knowledge point.
        if (course, target, section["kind"]) == ("chem_equilibrium", "review", "practice"):
            view = dict(source, items=[dict(i, kind="kp", target=target) if i is section else i
                                       for i in source["items"]])
        draft = conversion._compile(view, target, None, {}, None, nodes, split_practice=split_practice)
        controls.extend(draft["unsupported_interactions"])
        plans.extend(draft["plans"])
        if lesson is not None:
            lesson[target] = dict(narration=draft["narration"],
                                  narrations=draft.get("narrations") or {"reading": draft["narration"]})
        excerpt = EXCERPTS[course].get(target)
        if excerpt:
            cue = next((n for n in draft["narration"] if excerpt in n["quote"]), None)
            if not cue:
                raise ValueError("excerpt_missing:" + course + "/" + target)
            cues[target] = cue["target"]
    if set(cues) != set(EXCERPTS[course]):
        raise ValueError("cue_drift")
    covered = {a for p in plans for a in p["anchors"]} - {o["anchor"] for o in omitted}
    report = dict(counts=source["report"]["counts"], sections=len(sections), scenes=len(plans),
                  simulations=sum(p["role"] == "simulation" for p in plans),
                  assets=sum(len(p["assets"]) for p in plans), unsupported=controls + omitted,
                  unmapped=[dict(anchor=i["anchor"], kind=i["kind"]) for i in source["items"]
                            if i["anchor"] not in covered],
                  questions=[dict(anchor=i["anchor"], kind=i["kind"], visible=i["anchor"] in covered)
                             for i in source["items"] if i["kind"] in {"practice", "example"}],
                  local_only=[p["kp_id"] for p in plans if p["role"] == "reading" and p["kp_id"] not in cues])
    return dict(course_id=course, title=title, plans=plans, status="preview", cues=cues,
                source={k: source[k] for k in ("revision", "path", "sha256")}, report=report)


def finish(course, generated):
    for order, plan in enumerate(course["plans"], 1):
        scene = plan["scene"]
        scene["order"] = order
        target = plan["kp_id"]
        if plan["role"] == "reading" and target in generated:
            guide = generated[target]["guide"]
            selector = course["cues"][target] if guide["highlight"] == "excerpt" else "#reading"
            scene["actions"][:0] = [dict(type="speech", text=guide["question"]),
                                    dict(type="widget_highlight", target=selector),
                                    dict(type="speech", text=guide["speech"])]
    revision = _sha(_json([course["source"], course["plans"]]))
    for order, plan in enumerate(course["plans"], 1):
        key = f"{revision}:{order}"
        plan.update(revision=revision, segment_id=key)
        scene = plan["scene"]
        scene.update(id="scene_" + _sha(key)[:16], stageId="stage_" + revision[:16])
        for i, action in enumerate(scene["actions"]):
            action["id"] = conversion.native._action_id(key, i)
        diagnostics = []
        conversion.native._validate_scene(plan, diagnostics)
        if diagnostics:
            raise ValueError("invalid_scene")
    course.update(course_version=revision, rehearsal_sha256=revision)


def save(path, value):
    with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as file:
        file.write(_json(value))
    os.replace(file.name, path)


MODEL = "deepseek-flash"
LIMIT = 0.20
PROMPT = """You are an English teacher. Read a short topic and excerpt. Return one JSON object.
Use exactly these three keys with string values, no markdown and no explanations.
{"question":"What relationship do you notice?","speech":"Read the passage and compare the quantities.","highlight":"excerpt"}
Adapt both sentences to this topic. The question must be a single open question ending with the ASCII
question mark ?. The speech is one short reading instruction. Use fewer than 15 words per sentence.
The highlight must be either "excerpt" or "page". Never give solutions, answers, calculations, links or markup."""


class Blocked(ValueError):
    """Only stable, non-sensitive codes may be reported to the terminal."""


def estimate(prompt, completion):
    return compute_cost_rmb(MODEL, prompt, completion, env={"LLM_PRICE_PERIOD": "peak"})


def request(course, target):
    return dict(model=MODEL, messages=[dict(role="system", content=PROMPT),
                                     dict(role="user", content=COURSES[course][0] + "\n" + EXCERPTS[course][target])],
                response_format={"type": "json_object"}, thinking={"type": "disabled"}, max_tokens=256)


def validate(result):
    guide = result["guide"]
    if not isinstance(guide, dict) or set(guide) != {"question", "speech", "highlight"}:
        raise Blocked("guide_fields")
    if guide["highlight"] not in ("page", "excerpt"):
        raise Blocked("guide_highlight")
    for field in ("question", "speech"):
        value = guide[field]
        if not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise Blocked("guide_" + field + "_length")
        if re.search(r"[<>@=\x00-\x1f]|https?:|\b(answer|solution)\s*(is|:)", value, re.I):
            raise Blocked("guide_" + field + "_content")
    if not guide["question"].strip().endswith(("?", "？")):
        raise Blocked("guide_question_punctuation")
    usage = result["usage"]
    if (canonical_model(result["model"]) != MODEL or len(usage) != 2
            or not all(type(n) is int and 0 < n <= m for n, m in zip(usage, (1024, 256)))):
        raise Blocked("invalid_usage")
    return result


def generate(courses, out):
    load_env_file()
    base = os.getenv("LLM_BASE_URL", "").rstrip("/")
    key = os.getenv("LLM_API_KEY", "").strip()
    if not key or not base.startswith("https://") or os.getenv("LLM_MODEL") != MODEL:
        raise ValueError("LLM_configuration_required")
    jobs = [(c["course_id"], t) for c in courses for t in c["cues"]]
    peak = estimate(1024, 256)
    cache = out / "cache"
    cache.mkdir(exist_ok=True, mode=0o700)
    ledger = out / "attempts"
    ledger.mkdir(exist_ok=True, mode=0o700)
    spent = sum(json.loads(p.read_text())["peak_cny"] for p in ledger.glob("*.json"))
    results = {c["course_id"]: {} for c in courses}
    pending = []
    for course, target in jobs:
        payload = request(course, target)
        fingerprint = _sha(_json([base, COURSES[course][2], payload]))
        path = cache / (fingerprint + ".json")
        if path.exists():
            stored = json.loads(path.read_text())
            if stored["checksum"] != _sha(_json([fingerprint, stored["result"]])):
                raise Blocked("cache_drift")
            results[course][target] = validate(stored["result"])
        else:
            pending.append((course, target, payload, fingerprint, path))
    if spent + len(pending) * peak > LIMIT:
        raise Blocked("budget_exceeded")

    def run(job):
        course, target, payload, fingerprint, path = job
        record = ledger / (uuid4().hex + ".json")
        audit = dict(course=course, target=target, fingerprint=fingerprint, peak_cny=peak, status="reserved")
        save(record, audit)
        try:
            response = httpx.post(base + "/chat/completions", headers={"Authorization": "Bearer " + key},
                                  json=payload, timeout=60)
            if isinstance(response.status_code, int) and response.status_code >= 400:
                raise Blocked(f"http_{response.status_code}")
            response.raise_for_status()
            body = response.json()
            usage = [body["usage"][k] for k in ("prompt_tokens", "completion_tokens")]
            if canonical_model(body["model"]) != MODEL or not all(type(n) is int and n > 0 for n in usage):
                raise Blocked("invalid_usage")
            audit.update(usage=usage, peak_cny=estimate(*usage))
            choice = body["choices"][0]
            if choice["finish_reason"] != "stop":
                raise Blocked("incomplete")
            guide = json.loads(choice["message"]["content"])
            result = validate(dict(guide=guide, model=body["model"], usage=usage))
            save(path, dict(result=result, checksum=_sha(_json([fingerprint, result]))))
            audit["status"] = "ok"
            return result
        except Exception as exc:
            audit["status"] = str(exc) if isinstance(exc, Blocked) else type(exc).__name__
            raise Blocked(f"{course}/{target}/{audit['status']}") from None
        finally:
            save(record, audit)

    for job in pending:
        results[job[0]][job[1]] = run(job)
    return results


def build(mode, local=LOCAL, selected=None):
    out = local / "maic15"
    if selected:
        out /= selected
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect((local / "new-book.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        courses = [compile_course(snapshot(conn, c), c) for c in COURSES if not selected or selected == c]
    results, attempts = {}, []
    if mode == "generate":
        # A single course and the full batch consume the same budget and cache.
        shared = local / "maic15"
        with (shared / "generation.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            results = generate(courses, shared)
            attempts = [json.loads(p.read_text()) for p in (shared / "attempts").glob("*.json")]
    cumulative = round(sum(a["peak_cny"] for a in attempts), 6)
    if attempts:
        print("cumulative_peak_cny", cumulative)
    for course in courses:
        generated = results.get(course["course_id"], {})
        finish(course, generated)
        course["report"].update(generated=len(generated), version=course["course_version"],
                                source=course["source"], usage={k: v["usage"] for k, v in generated.items()},
                                peak_cny=sum(estimate(*v["usage"]) for v in generated.values()))
    name = "preview" if mode == "generate" else "offline"
    save(out / (name + "-report.json"), dict(status="unreviewed", budget_cny=LIMIT,
         cumulative_peak_cny=cumulative, failed_or_reserved=sum(a["status"] != "ok" for a in attempts),
         blockers=["teacher_review_required", "unsupported_controls", "question_linking_unverified"],
         courses={c["course_id"]: c["report"] for c in courses}))
    save(out / (name + ".json"), dict(contractVersion="0.35.0", courses=courses))
    print(name, [(c["course_id"], len(c["plans"]), c["report"]["generated"]) for c in courses])


def script_comparison(previous, course):
    """Local review copy in playback order. Keep original source text out of version control."""
    lines = ["# Heating effect · teacher review", "", "Unreviewed. Student responses are absent."]
    for plan in course["plans"]:
        target, role = plan["kp_id"], plan["role"]
        current = course["teacher_script"][target]
        if role == "intro":
            lines.extend(["", f"## {target}", "", current["question"], "", current["understand"]])
        lines.extend(["", f"### {role}", ""])
        if target == "heat":
            lines.extend(["**Earlier speech**", ""])
            lines.extend(unit["text"] + "\n" for unit in previous["teacher_script"][target]["speech_units"]
                         if unit["scene"] == role)
        lines.extend(["**Current playback**", ""])
        refs = {ref["selector"]: ref["quote"] for ref in current["source_refs"] if ref["scene"] == role}
        for action in plan["scene"]["actions"]:
            if action["type"] == "speech":
                lines.extend([action["text"], ""])
            else:
                focus = action.get("target") or action.get("elementId") or _json(action["state"])
                lines.extend([f'`{action["type"]} {focus}`', ""])
                if focus in refs:
                    lines.extend(["> " + refs[focus], ""])
    return "\n".join(lines)


def build_teacher_script(local=LOCAL, selected=None, *, revise=False):
    """MAIC-15A: replace template speech with LLM-written natural teacher scripts."""
    if selected not in (None, "physics_heat"):
        raise ValueError("teacher_script_course_unsupported")
    original = local / "maic15-script"
    out = local / "maic15-revised" if revise else original
    with closing(sqlite3.connect((local / "new-book.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as conn:
        source = snapshot(conn, "physics_heat")
    lesson = {}
    course = compile_course(source, "physics_heat", lesson=lesson, split_practice=True)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    specs = teacher_script.build_specs(course, lesson)
    if revise:
        previous, = json.loads((original / "preview.json").read_text(encoding="utf-8"))["courses"]
        if previous["source"] != course["source"] or previous["course_id"] != course["course_id"]:
            raise teacher_script.Blocked("source_changed")
        generated = teacher_script.revise_heat(previous, specs)
        course["report"].update(parent_version=previous["course_version"], edited_targets=["heat"])
    else:
        load_env_file()
        generated = teacher_script.generate(course, lesson, out)
    results = generated["results"]
    failures = []
    for spec in specs:
        result = results.get(spec["target"], {})
        if result.get("status") != "generated":
            failures.append(dict(target=spec["target"], errors=result.get("errors") or ["missing"],
                                 anchors=[cue["selector"] for cues in spec["role_cues"].values() for cue in cues]))
    if failures:
        save(out / "last-failure.json", dict(source=course["source"], failures=failures))
        raise teacher_script.Blocked("teacher_script_incomplete")
    ok = len(specs)
    records = teacher_script.apply_scripts(course, specs, results)
    finish(course, {})
    course["teacher_script"] = records
    usage = {target: result["usage"] for target, result in results.items() if result["status"] == "generated"}
    course["report"].update(generated=ok, version=course["course_version"], source=course["source"],
                            usage=usage, peak_cny=round(sum(estimate(*item) for item in usage.values()), 6),
                            script_fallbacks=[])
    blockers = ["teacher_review_required", "unsupported_controls", "question_linking_unverified"]
    save(out / "preview-report.json", dict(
        status="unreviewed", budget_cny=teacher_script.LIMIT,
        cumulative_peak_cny=generated["spent"], failed_or_reserved=generated["failed_or_reserved"],
        blockers=blockers, courses={course["course_id"]: course["report"]},
    ))
    save(out / "preview.json", dict(contractVersion="0.35.0", courses=[course]))
    if revise:
        (out / "comparison.md").write_text(script_comparison(previous, course), encoding="utf-8")
    print("teacher-script", [(course["course_id"], len(course["plans"]), ok, 0)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["offline", "generate", "teacher-script", "revise-heat"])
    parser.add_argument("--course", choices=COURSES)
    args = parser.parse_args()
    try:
        if args.mode in ("teacher-script", "revise-heat"):
            build_teacher_script(selected=args.course, revise=args.mode == "revise-heat")
        else:
            build(args.mode, selected=args.course)
    except Exception as exc:
        reason = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[a-zA-Z0-9_:/-]{1,80}", str(exc)) else type(exc).__name__
        print("blocked", reason)
        raise SystemExit(1)
