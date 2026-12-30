"""MAIC-15A: natural teacher scripts for the OpenMAIC pilot classroom.

The compiled pilot scenes (intro slide, optional simulation widget, textbook
reading page) only carry short template speech and extracted source quotes.
This module asks the LLM once per knowledge point for the teacher's actual
explanation and pointer actions for every scene of that KP, validates the
result strictly, and keeps source references, visual actions, independent
speech and expected understanding as separate records. Incomplete batches are reported
without replacing the last complete preview.
"""
from __future__ import annotations

import copy
import difflib
import html as html_lib
import json
import math
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import httpx

from app import openmaic_scenes as native
from app.openmaic_new_book import _json, _sha
from llm.pricing import canonical_model, compute_cost_rmb
from runtime.teaching.prompts import read_prompt

SCHEMA = "openmaic-teacher-script/1"
MODEL = "deepseek-flash"
MAX_TOKENS = 2400
ATTEMPTS = 3  # first call + up to 2 retries
LIMIT = 1.50  # CNY, peak-price upper bound shared by the teacher-script batch
PROMPT_PATH = "openmaic/teacher_script/system.md"

SPEECH_MAX_CHARS = 480
SCENE_SPEECH_LIMIT = {"intro": 1000, "simulation": 1800, "reading": 2400, "practice": 2000}
SCENE_ACTION_LIMIT = 16
SPEECH_PER_SCENE_LIMIT = 8
SIMILARITY_LIMIT = 0.88

_READING_BANNED = re.compile(
    r"\b(?:read|reading|study|follow)\s+(?:the|this|that|these|those)?\s*"
    r"(?:passage|excerpt|text|page|section|paragraph|chapter)\b"
    r"|\bread along\b|\bread it\b|\b(?:read|reading)\s+through\b",
    re.I,
)
_PRAISE = re.compile(
    r"\b(?:great job|good job|well done|excellent work|fantastic work|awesome job|"
    r"wonderful work|nice work|brilliant work)\b",
    re.I,
)
_SPEAKER = re.compile(
    r"(?im)^\s*(?:teacher|student|classmate|assistant|narrator|ai|tutor|pupil|learner)\s*[:\-–—]"
    r"|[\(\[（]\s*(?:teacher|student|classmate|assistant|narrator|tutor|老师|学生|同学|教师)\s*[\)\]）]"
    r"|\b(?:the\s+)?student\s+(?:says|said|asks|asked|replies|replied|answers|answered)\b"
    r"|\b(?:she|he|they)\s+says\b",
    re.I,
)
_STAGE_DIRECTION = re.compile(
    r"\([^)]*\b(?:voice|tone|pause|whisper|laugh|sigh|cheerful|excited|smiling|"
    r"pointing|gesture|energetic)\b[^)]*\)",
    re.I,
)
_TTS_UNSAFE = re.compile(r"[\\^_={}$|`²³~]")
_CJK = re.compile(r"[\u4e00-\u9fff]")
_LINKS = re.compile(r"https?://|www\.", re.I)
_TAG = re.compile(r"<[^>]+>")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


class Blocked(ValueError):
    """Only stable, non-sensitive codes may be reported to the terminal."""


def _plain(markup: str) -> str:
    return " ".join(html_lib.unescape(_TAG.sub(" ", markup or "")).split())


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def _save(path: Path, value: object) -> None:
    with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as file:
        file.write(_json(value))
    os.replace(file.name, path)


def estimate(prompt_tokens: int, completion_tokens: int) -> float:
    cost = compute_cost_rmb(MODEL, prompt_tokens, completion_tokens, env={"LLM_PRICE_PERIOD": "peak"})
    return float(cost or 0.0)


# ---------------------------------------------------------------------------
# Lesson specs → public context
# ---------------------------------------------------------------------------


def build_specs(course: dict, lesson: dict) -> list[dict]:
    """Group compiled pilot plans by knowledge point and collect public context."""
    grouped: dict[str, dict[str, dict]] = {}
    for plan in course["plans"]:
        grouped.setdefault(plan["kp_id"], {})[plan["role"]] = plan
    order = list(grouped)
    specs: list[dict] = []
    for index, target in enumerate(order, start=1):
        plans = grouped[target]
        if "intro" not in plans or "reading" not in plans:
            raise ValueError("lesson_scene_missing")
        intro = plans["intro"]
        elements: dict[str, dict[str, str]] = {}
        for element in intro["scene"]["content"]["canvas"]["elements"]:
            element_id = element.get("id", "")
            if element_id.startswith("text_title_"):
                elements["title"] = {"id": element_id, "text": _plain(element.get("content", ""))}
            elif element_id.startswith("text_body_"):
                elements["body"] = {"id": element_id, "text": _plain(element.get("content", ""))}
        if set(elements) != {"title", "body"}:
            raise ValueError("intro_elements_missing")
        entry = lesson.get(target) or {}
        narrations = entry.get("narrations") or {"reading": entry.get("narration") or []}
        role_cues = {
            role: [
                {"selector": item["target"], "text": item["quote"]}
                for item in (narrations.get(role) or [])
                if item.get("target") and item.get("quote")
            ]
            for role in ("reading", "practice")
        }
        cues = role_cues["reading"]
        cue_selector = (course.get("cues") or {}).get(target)
        key_point = next(
            (cue["text"] for cue in cues if cue["selector"] == cue_selector),
            cues[0]["text"] if cues else "",
        )
        simulation = plans.get("simulation")
        sim_meta = None
        if simulation is not None:
            evidence = (simulation.get("evidence") or {}).get("action") or {}
            config = simulation["scene"]["content"].get("widgetConfig") or {}
            sim_meta = {
                "description": config.get("description") or "",
                "targets": list(evidence.get("targets") or []),
                "hidden_targets": list(evidence.get("hiddenTargets") or []),
                "variables": [
                    {key: var.get(key) for key in ("name", "min", "max", "step", "default", "unit") if key in var}
                    for var in (evidence.get("variables") or [])
                    if isinstance(var, dict)
                ],
            }
        roles = ["intro"] + (["simulation"] if simulation is not None else []) + ["reading"]
        if "practice" in plans:
            roles.append("practice")
        specs.append(
            {
                "target": target,
                "title": intro["scene"]["title"],
                "order": index,
                "total": len(order),
                "is_first": index == 1,
                "is_last": index == len(order),
                "key_point": key_point,
                "cues": cues,
                "role_cues": role_cues,
                "elements": elements,
                "simulation": sim_meta,
                "roles": roles,
                "plans": plans,
            }
        )
    return specs


def public_context(course: dict, specs: list[dict], index: int, previous_takeaway: str | None = None) -> dict:
    """The JSON input sent to the model for one knowledge point (public text only)."""
    spec = specs[index]
    previous = specs[index - 1] if index > 0 else None
    following = specs[index + 1] if index + 1 < len(specs) else None
    scenes: list[dict] = [
        {
            "role": "intro",
            "type": "slide",
            "elements": [{"ref": ref, "text": info["text"]} for ref, info in spec["elements"].items()],
        }
    ]
    if spec["simulation"] is not None:
        simulation = spec["simulation"]
        scenes.append(
            {
                "role": "simulation",
                "type": "interactive",
                "description": simulation["description"],
                "targets": simulation["targets"],
                "hidden_targets": simulation["hidden_targets"],
                "variables": simulation["variables"],
            }
        )
    scenes.append(
        {
            "role": "reading",
            "type": "interactive",
            "description": (
                "Textbook excerpt page. Only #cueN selectors can be highlighted; "
                "skip headings, part numbers, table rows and repetitive lists."
            ),
            "cues": spec["role_cues"]["reading"],
        }
    )
    if "practice" in spec["roles"]:
        scenes.append(
            {
                "role": "practice",
                "type": "interactive",
                "description": (
                    "Worked example and practice questions page for this knowledge point. "
                    "Only #cueN selectors can be highlighted; cue texts include the question "
                    "labels. Walk through a worked example's reasoning if one is labelled; for "
                    "numbered practice questions ask the student to attempt them and do not "
                    "reveal final answers that are not on the page."
                ),
                "cues": spec["role_cues"]["practice"],
            }
        )
    return {
        "course": {
            "title": course.get("title") or "",
            "language": "en",
            "session": {
                "index": spec["order"],
                "total": spec["total"],
                "is_first": spec["is_first"],
                "is_last": spec["is_last"],
            },
        },
        "outline": [{"target": item["target"], "title": item["title"]} for item in specs],
        "previous": (
            {"title": previous["title"], **({"takeaway": previous_takeaway} if previous_takeaway else {})}
            if previous
            else None
        ),
        "next": {"title": following["title"]} if following else None,
        "kp": {
            "target": spec["target"],
            "title": spec["title"],
            "key_point": spec["key_point"],
            "scenes": scenes,
        },
    }


# ---------------------------------------------------------------------------
# Validation and rendering
# ---------------------------------------------------------------------------


def _speech_issues(text: object, quotes: list[str]) -> list[str]:
    if not isinstance(text, str) or not text.strip():
        return ["speech text is empty"]
    text = text.strip()
    issues: list[str] = []
    if len(text) > SPEECH_MAX_CHARS:
        issues.append("speech is too long")
    if "\n" in text or "\r" in text:
        issues.append("speech must be a single paragraph")
    if re.search(r"[<>]", text):
        issues.append("speech must not contain HTML")
    if _CJK.search(text):
        issues.append("speech must be English")
    if _TTS_UNSAFE.search(text):
        issues.append("speech must verbalize formulas and operators for TTS")
    if _LINKS.search(text):
        issues.append("speech must not contain links")
    if _SPEAKER.search(text):
        issues.append("speech must keep a single teacher voice")
    if _STAGE_DIRECTION.search(text):
        issues.append("speech must not contain stage directions")
    if re.search(r"\bknowledge points?\b|\b(?:this|our|the) (?:slide|topic) is (?:called|titled)\b", text, re.I):
        issues.append("speech must teach without announcing metadata")
    if _READING_BANNED.search(text):
        issues.append("speech must explain, not ask the student to read")
    if _PRAISE.search(text):
        issues.append("speech must not praise without a student response")
    # Screen for read-aloud recaps only: a short quoted phrase followed by an
    # explanation is allowed, but a speech whose sentences are all just source
    # sentences (verbatim or lightly reworded) is rejected.
    targets = [_norm(quote) for quote in quotes]
    targets = [target for target in targets if len(target) >= 24]
    sentences = [part for part in _SENTENCE.split(text) if len(_norm(part)) >= 24]
    if targets and sentences:
        def recap(sentence: str) -> bool:
            normalized = _norm(sentence)
            for target in targets:
                if normalized == target:
                    return True
                if (
                    difflib.SequenceMatcher(None, normalized, target).ratio() >= SIMILARITY_LIMIT
                    and len(normalized) <= len(target) * 1.15 + 12
                ):
                    return True
            return False

        if all(recap(sentence) for sentence in sentences):
            issues.append("speech repeats source text verbatim")
    return issues


def render_actions(script: dict, spec: dict) -> dict[str, list[dict]]:
    """Convert validated script actions into OpenMAIC native actions (without ids)."""
    rendered: dict[str, list[dict]] = {}
    for role in spec["roles"]:
        actions: list[dict] = []
        for raw in script["scenes"][role]["actions"]:
            kind = raw["type"]
            if kind == "speech":
                actions.append({"type": "speech", "text": raw["text"].strip()})
            elif role == "intro":
                actions.append({"type": kind, "elementId": spec["elements"][raw["target"]]["id"]})
            elif kind == "widget_setState":
                actions.append({"type": kind, "state": copy.deepcopy(raw["state"])})
            else:
                action = {"type": kind, "target": raw["target"]}
                if kind == "widget_annotation" and "content" in raw:
                    action["content"] = raw["content"].strip()
                actions.append(action)
        rendered[role] = actions
    return rendered


def validate_script(script: object, spec: dict) -> list[str]:
    """Return human-readable validation issues (empty when the script is usable)."""
    issues: list[str] = []
    if not isinstance(script, dict):
        return ["script must be a JSON object"]
    if set(script) != {"question", "understand", "takeaway", "scenes"}:
        return ["script must have exactly question, understand, takeaway and scenes"]
    question, understand, takeaway = script.get("question"), script.get("understand"), script.get("takeaway")
    if (
        not isinstance(question, str)
        or not question.strip()
        or len(question.strip()) > 200
        or not question.strip().endswith("?")
        or re.search(r"[<>]", question)
    ):
        issues.append("question must be one open question ending with ?")
    for name, value, limit in (("understand", understand, 600), ("takeaway", takeaway, 300)):
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit or re.search(r"[<>]", value):
            issues.append(f"{name} must be a short plain-text string")
    scenes = script.get("scenes")
    if not isinstance(scenes, dict) or set(scenes) != set(spec["roles"]):
        issues.append("scenes must contain exactly: " + ", ".join(spec["roles"]))
        return issues
    quotes = [cue["text"] for cues in spec["role_cues"].values() for cue in cues] + [spec["key_point"]]
    cue_selectors = {
        role: {cue["selector"] for cue in cues} for role, cues in spec["role_cues"].items()
    }
    simulation = spec["simulation"]
    sim_targets = set(simulation["targets"]) if simulation else set()
    sim_vars = {var["name"]: var for var in (simulation["variables"] if simulation else [])}
    speeches: list[str] = []
    for role in spec["roles"]:
        body = scenes.get(role)
        if not isinstance(body, dict) or set(body) != {"actions"} or not isinstance(body["actions"], list):
            issues.append(f'{role}: expected {{"actions": [...]}}')
            continue
        actions = body["actions"]
        if not 2 <= len(actions) <= SCENE_ACTION_LIMIT:
            issues.append(f"{role}: expected 2-{SCENE_ACTION_LIMIT} actions")
        speech_count = 0
        total_chars = 0
        visual_count = 0
        highlights: list[str] = []
        for index, action in enumerate(actions):
            where = f"{role}[{index}]"
            if not isinstance(action, dict):
                issues.append(f"{where}: action must be an object")
                continue
            kind = action.get("type")
            if kind == "speech":
                speech_count += 1
                if set(action) != {"type", "text"}:
                    issues.append(f"{where}: speech must only have type and text")
                text = action.get("text")
                if isinstance(text, str):
                    total_chars += len(text.strip())
                    speeches.append(text.strip())
                issues.extend(f"{where}: {item}" for item in _speech_issues(text, quotes))
                continue
            if role == "intro":
                visual_count += 1
                if kind not in ("spotlight", "laser"):
                    issues.append(f"{where}: intro only allows speech, spotlight and laser")
                elif set(action) - {"type", "target"} or action.get("target") not in spec["elements"]:
                    issues.append(f"{where}: intro target must be title or body")
            elif role in ("reading", "practice"):
                if kind != "widget_highlight":
                    issues.append(f"{where}: {role} only allows speech and widget_highlight")
                elif set(action) != {"type", "target"} or action.get("target") not in cue_selectors[role]:
                    issues.append(f"{where}: {role} target must be a listed cue selector")
                else:
                    highlights.append(action["target"])
            else:
                visual_count += 1
                if kind == "widget_setState":
                    state = action.get("state")
                    if set(action) != {"type", "state"} or not isinstance(state, dict) or not state:
                        issues.append(f"{where}: widget_setState needs a non-empty state of declared variables")
                    else:
                        for name, value in state.items():
                            variable = sim_vars.get(name)
                            if variable is None:
                                issues.append(f"{where}: unknown variable {name}")
                            elif (
                                not isinstance(value, (int, float))
                                or isinstance(value, bool)
                                or value < variable.get("min", value)
                                or value > variable.get("max", value)
                            ):
                                issues.append(f"{where}: {name} is outside its range")
                elif kind in ("widget_highlight", "widget_annotation", "widget_reveal"):
                    allowed = {"type", "target", "content"} if kind == "widget_annotation" else {"type", "target"}
                    if set(action) - allowed:
                        issues.append(f"{where}: unexpected fields on {kind}")
                    if action.get("target") not in sim_targets:
                        issues.append(f"{where}: target is not listed in the simulation inventory")
                    if "content" in action:
                        content = action["content"]
                        if (
                            not isinstance(content, str)
                            or not content.strip()
                            or len(content) > 160
                            or re.search(r"[<>]", content)
                        ):
                            issues.append(f"{where}: annotation content must be short plain text")
                else:
                    issues.append(f"{where}: simulation only allows speech and widget actions")
        if speech_count < 1:
            issues.append(f"{role}: at least one speech is required")
        if speech_count > SPEECH_PER_SCENE_LIMIT:
            issues.append(f"{role}: at most {SPEECH_PER_SCENE_LIMIT} speeches")
        if total_chars > SCENE_SPEECH_LIMIT[role]:
            issues.append(
                f"{role}: total speech is too long ({total_chars} characters, limit {SCENE_SPEECH_LIMIT[role]})"
            )
        if role == "intro":
            if visual_count < 1:
                issues.append("intro: at least one spotlight or laser is required")
            for index, action in enumerate(actions):
                if not isinstance(action, dict) or action.get("type") not in ("spotlight", "laser"):
                    continue
                following = actions[index + 1] if index + 1 < len(actions) else None
                if not isinstance(following, dict) or following.get("type") != "speech":
                    issues.append(f"intro[{index}]: every spotlight or laser must be followed immediately by speech")
                elif action.get("type") == "laser" and len(str(following.get("text") or "").strip()) > 120:
                    issues.append(
                        "intro[{0}]: the speech after a laser must be at most 120 characters (got {1})".format(
                            index, len(str(following.get("text") or "").strip())
                        )
                    )
        if role == "simulation" and spec["target"] == "heat":
            # A fixed script can set a baseline and invite a prediction. The
            # learner owns the change. No automatic reveal or scripted reply.
            baseline = {"current_a": 2, "resistance_ohm": 20}
            for action in actions:
                if not isinstance(action, dict):
                    continue
                if action.get("type") == "widget_reveal" or (
                    action.get("type") == "widget_setState" and action.get("state") != baseline
                ):
                    issues.append("simulation: leave the experiment to the learner")
            if not isinstance(actions[-1] if actions else None, dict) or not (
                actions[-1].get("type") == "speech" and str(actions[-1].get("text")).strip().endswith("?")
            ):
                issues.append("simulation: finish with an unanswered prediction")
            if any(re.search(r"\b(?:320|3200|quadruple\w*|four times|4 times|fourfold)\b", text, re.I)
                   for text in speeches):
                issues.append("simulation: do not disclose the predicted result")
        if role == "simulation" and visual_count < 1:
            issues.append("simulation: at least one widget action is required")
        if role in ("reading", "practice"):
            maximum = min(5, max(1, len(spec["role_cues"][role]) - 1))
            if not highlights:
                issues.append(f"{role}: at least one cue selector must be highlighted")
            elif len(highlights) != len(set(highlights)):
                issues.append(f"{role}: each cue selector may be highlighted at most once")
            elif len(highlights) > maximum:
                issues.append(
                    f"{role}: highlight at most {maximum} distinct cue selectors (got {len(highlights)})"
                )
    if speeches and not any("?" in text or "？" in text for text in speeches):
        issues.append("speech must pose the open question")
    if issues:
        return issues
    try:
        rendered = render_actions(script, spec)
    except Exception:  # noqa: BLE001 - malformed shape already reported above
        return ["actions could not be rendered"]
    for role in spec["roles"]:
        plan = copy.deepcopy(spec["plans"][role])
        plan["scene"]["actions"] = [dict(action, id=f"act_{i:02d}") for i, action in enumerate(rendered[role])]
        diagnostics: list[dict] = []
        native._validate_scene(plan, diagnostics)
        issues.extend(f"{role}: {item['code']}: {item['message']}" for item in diagnostics)
    return list(dict.fromkeys(issues))


# ---------------------------------------------------------------------------
# Generation with cache, ledger, budget and per-KP fallback
# ---------------------------------------------------------------------------


def request_payload(system_prompt: str, context: dict) -> dict:
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "Teaching script input:\n" + _json(context)},
        ],
        "response_format": {"type": "json_object"},
        "thinking": {"type": "disabled"},
        "max_tokens": MAX_TOKENS,
    }


def _read_cache(path: Path, fingerprint: str, spec: dict) -> dict | None:
    if not path.exists():
        return None
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    record = stored.get("result") if isinstance(stored, dict) else None
    if not isinstance(record, dict) or stored.get("checksum") != _sha(_json([fingerprint, record])):
        return None
    usage = record.get("usage")
    if (
        record.get("target") != spec["target"]
        or record.get("model") != MODEL
        or not isinstance(usage, list)
        or len(usage) != 2
    ):
        return None
    if validate_script(record.get("script"), spec):
        return None
    return {"status": "generated", **record}


def generate(course: dict, lesson: dict, out_dir: str | Path, *, post=None) -> dict:
    """Generate one teacher script per knowledge point in source order."""
    base = os.getenv("LLM_BASE_URL", "").rstrip("/")
    key = os.getenv("LLM_API_KEY", "").strip()
    if not key or not base.startswith("https://") or os.getenv("LLM_MODEL") != MODEL:
        raise ValueError("LLM_configuration_required")
    send = post or httpx.post
    out = Path(out_dir)
    cache = out / "cache"
    ledger = out / "attempts"
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    ledger.mkdir(parents=True, exist_ok=True, mode=0o700)
    spent = sum(json.loads(path.read_text(encoding="utf-8"))["peak_cny"] for path in ledger.glob("*.json"))
    system_prompt = read_prompt(PROMPT_PATH)
    specs = build_specs(course, lesson)
    source_sha = (course.get("source") or {}).get("sha256", "")
    results: dict[str, dict] = {}
    attempts: list[dict] = []
    for index, spec in enumerate(specs):
        target = spec["target"]
        previous = results.get(specs[index - 1]["target"]) if index else None
        previous_takeaway = (
            previous["script"]["takeaway"]
            if previous and previous.get("status") == "generated"
            else None
        )
        context = public_context(course, specs, index, previous_takeaway)
        payload = request_payload(system_prompt, context)
        fingerprint = _sha(_json([base, source_sha, payload]))
        path = cache / (fingerprint + ".json")
        cached = _read_cache(path, fingerprint, spec)
        if cached is not None:
            results[target] = cached
            continue
        messages = list(payload["messages"])
        last_errors = ["generation_failed"]
        generated = False
        for attempt in range(1, ATTEMPTS + 1):
            request = dict(payload, messages=messages)
            input_bound = max(1024, math.ceil(len(_json(messages).encode("utf-8")) / 2))
            reserve = estimate(input_bound, MAX_TOKENS)
            if spent + reserve > LIMIT:
                last_errors = ["budget_exceeded"]
                break
            record_path = ledger / (uuid4().hex + ".json")
            audit = {
                "course": course.get("course_id"),
                "target": target,
                "attempt": attempt,
                "fingerprint": fingerprint,
                "peak_cny": reserve,
                "status": "reserved",
            }
            _save(record_path, audit)
            script = None
            raw = None
            issues: list[str] | None = None
            try:
                response = send(
                    base + "/chat/completions",
                    headers={"Authorization": "Bearer " + key},
                    json=request,
                    timeout=60,
                )
                if isinstance(response.status_code, int) and response.status_code >= 400:
                    raise Blocked(f"http_{response.status_code}")
                response.raise_for_status()
                body = response.json()
                usage = [body["usage"]["prompt_tokens"], body["usage"]["completion_tokens"]]
                if canonical_model(body.get("model")) != MODEL or not all(
                    isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in usage
                ):
                    raise Blocked("invalid_usage")
                audit.update(usage=usage, peak_cny=estimate(*usage))
                choice = body["choices"][0]
                if choice.get("finish_reason") != "stop":
                    raise Blocked("incomplete")
                raw = choice["message"]["content"]
                try:
                    script = json.loads(raw)
                except (TypeError, ValueError):
                    script = None
                    issues = ["response is not valid JSON"]
                if issues is None:
                    issues = validate_script(script, spec)
                if issues:
                    audit["status"] = "invalid"
                    audit["errors"] = issues[:12]
                    last_errors = issues[:12]
                    script = None
                else:
                    audit["status"] = "ok"
            except Blocked as exc:
                code = str(exc) if re.fullmatch(r"[a-zA-Z0-9_:/-]{1,80}", str(exc)) else "blocked"
                audit["status"] = code
                last_errors = [code]
            except Exception as exc:  # noqa: BLE001 - record type name only (may carry secrets)
                audit["status"] = type(exc).__name__
                last_errors = [type(exc).__name__]
            finally:
                _save(record_path, audit)
            spent += audit.get("peak_cny", reserve)
            attempts.append(
                {"target": target, "attempt": attempt, "status": audit["status"], "peak_cny": audit.get("peak_cny", reserve)}
            )
            if script is not None:
                result = dict(script=script, model=MODEL, usage=audit.get("usage"), target=target)
                _save(path, dict(result=result, checksum=_sha(_json([fingerprint, result]))))
                results[target] = {"status": "generated", **result}
                generated = True
                break
            if raw is not None and issues:
                messages = payload["messages"] + [
                    {"role": "assistant", "content": raw},
                    {
                        "role": "user",
                        "content": "That JSON was rejected by the lesson validator:\n- "
                        + "\n- ".join(issues[:8])
                        + "\nReturn the complete corrected JSON object only.",
                    },
                ]
            elif issues:
                messages = payload["messages"] + [
                    {"role": "user", "content": "Your previous response was not valid JSON. Return only the JSON object."}
                ]
        if not generated:
            results[target] = {"status": "fallback", "errors": last_errors}
    failed = sum(1 for result in results.values() if result["status"] != "generated")
    return {
        "results": results,
        "spent": round(spent, 6),
        "failed_or_reserved": failed,
        "attempts": attempts,
    }


def apply_scripts(course: dict, specs: list[dict], results: dict[str, dict]) -> dict[str, dict]:
    """Replace plan actions for generated KPs and keep separate review records."""
    records: dict[str, dict] = {}
    for spec in specs:
        target = spec["target"]
        result = results.get(target) or {}
        if result.get("status") == "generated":
            script = result["script"]
            rendered = render_actions(script, spec)
            for role, actions in rendered.items():
                spec["plans"][role]["scene"]["actions"] = actions
            speech_units: list[dict] = []
            visual_actions: list[dict] = []
            source_refs: list[dict] = []
            for role in spec["roles"]:
                for index, action in enumerate(script["scenes"][role]["actions"]):
                    if action["type"] == "speech":
                        speech_units.append({"scene": role, "index": index, "text": action["text"].strip()})
                        continue
                    visual = {"scene": role, "index": index, "type": action["type"]}
                    if role == "intro":
                        visual["target"] = action["target"]
                        visual["elementId"] = spec["elements"][action["target"]]["id"]
                    elif "target" in action:
                        visual["target"] = action["target"]
                    if "state" in action:
                        visual["state"] = copy.deepcopy(action["state"])
                    if "content" in action:
                        visual["content"] = action["content"]
                    visual_actions.append(visual)
                    if role in ("reading", "practice") and action["type"] == "widget_highlight":
                        quote = next(
                            (cue["text"] for cue in spec["role_cues"][role] if cue["selector"] == action["target"]),
                            None,
                        )
                        if quote is not None:
                            source_refs.append({"scene": role, "selector": action["target"], "quote": quote})
            records[target] = {
                "status": "generated",
                "question": script["question"],
                "understand": script["understand"],
                "takeaway": script["takeaway"],
                "source_refs": source_refs,
                "visual_actions": visual_actions,
                "speech_units": speech_units,
            }
        else:
            records[target] = {
                "status": "fallback",
                "errors": list(result.get("errors") or ["missing"]),
                "template_actions_preserved": True,
            }
    return records


def revise_heat(previous: dict, specs: list[dict]) -> dict:
    """Revalidate the retained public script against freshly compiled scene inventories."""
    results = {}
    for spec in specs:
        target = spec["target"]
        if target == "heat":
            script = json.loads(read_prompt("openmaic/teacher_script/heat.json"))
        else:
            record = previous["teacher_script"][target]
            script = {name: record[name] for name in ("question", "understand", "takeaway")}
            scenes = script["scenes"] = {role: {"actions": []} for role in spec["roles"]}
            units = [dict(unit, type="speech") for unit in record["speech_units"]]
            for unit in sorted(units + record["visual_actions"], key=lambda item: item["index"]):
                action = {k: v for k, v in unit.items() if k not in ("index", "scene", "elementId")}
                scenes[unit["scene"]]["actions"].append(action)
        errors = validate_script(script, spec)
        results[target] = (dict(status="fallback", errors=errors) if errors else
                           dict(status="generated", script=script, usage=[0, 0]))
    return dict(results=results, spent=0, failed_or_reserved=0)
