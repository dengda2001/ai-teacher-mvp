"""MAIC-15C-2D: generate and version guided-board specs for any knowledge point.

Input: any pilot preview course + kp target with a 15A teacher_script.
Output: a validated `openmaic-guided-board/1` candidate spec. Includes an
append-only SQLite store for teacher review/approval/rollback. No per-course
branches; the heat spec is not modified by this module.
"""
from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import httpx

from app import openmaic_guided_board as guided
from app.openmaic_new_book import _json, _sha
from llm.pricing import canonical_model, compute_cost_rmb
from runtime.teaching.prompts import read_prompt

MODEL = "deepseek-flash"
MAX_TOKENS = 3000
ATTEMPTS = 3
LIMIT = 0.50  # CNY peak-price upper bound per generation batch
PROMPT_PATH = "openmaic/guided_board/system.md"

TAG = re.compile(r"<[^>]+>")


class Blocked(ValueError):
    """Only stable, non-sensitive codes may be reported to the terminal."""


def estimate(prompt_tokens: int, completion_tokens: int) -> float:
    cost = compute_cost_rmb(MODEL, prompt_tokens, completion_tokens, env={"LLM_PRICE_PERIOD": "peak"})
    return float(cost or 0.0)


def _plain(markup: str) -> str:
    return " ".join(TAG.sub(" ", markup or "").split())


def _save(path: Path, value: object) -> None:
    with NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as file:
        file.write(_json(value))
    os.replace(file.name, path)


def build_context(course: dict, target: str) -> dict:
    """Collect the public lesson material for one knowledge point."""
    plans = course.get("plans") or []
    kp_plans = [plan for plan in plans if plan.get("kp_id") == target]
    intro = next((plan for plan in kp_plans if plan.get("role") == "intro"), None)
    if intro is None:
        raise ValueError("intro_missing")
    scripts = course.get("teacher_script") or {}
    script = scripts.get(target)
    if not isinstance(script, dict) or script.get("status") != "generated":
        raise ValueError("teacher_script_missing")
    speech = [
        {"scene": unit.get("scene"), "text": unit["text"]}
        for unit in script.get("speech_units") or []
        if isinstance(unit, dict) and isinstance(unit.get("text"), str) and unit["text"].strip()
    ]
    if not speech:
        raise ValueError("teacher_script_missing")
    quotes: list[dict[str, str]] = []
    for ref in script.get("source_refs") or []:
        if (isinstance(ref, dict) and isinstance(ref.get("selector"), str)
                and isinstance(ref.get("quote"), str) and ref["quote"].strip()):
            item = {"selector": ref["selector"], "text": ref["quote"]}
            if item not in quotes:
                quotes.append(item)
    elements = ((intro.get("scene") or {}).get("content") or {}).get("canvas", {}).get("elements") or []
    body = next((_plain(el.get("content", "")) for el in elements if str(el.get("id", "")).startswith("text_body_")), "")
    return {
        "course": {"title": course.get("title") or "", "language": "en"},
        "kp": {
            "target": target,
            "title": (intro.get("scene") or {}).get("title") or "",
            "intro_line": body,
            "question": script.get("question") or "",
            "understand": script.get("understand") or "",
            "takeaway": script.get("takeaway") or "",
        },
        "teacher_script": speech,
        "source_quotes": quotes,
    }


def validate_candidate(spec: object, context: dict) -> list[str]:
    """Return validation issues; empty means the candidate is usable."""
    try:
        guided.validate_spec(spec)
    except ValueError as exc:
        return [str(exc)]
    assert isinstance(spec, dict)
    issues: list[str] = []
    if spec["kp_id"] != context["kp"]["target"]:
        issues.append("kp_id must match the requested target")
    lines = spec["lines"]
    parts = sum(len(line["parts"]) for line in lines)
    steps = spec["steps"]
    if not 3 <= len(lines) <= 12:
        issues.append("lines must contain 3-12 entries")
    if not 4 <= parts <= 60:
        issues.append("total parts must be within 4-60")
    if not 5 <= len(steps) <= 30:
        issues.append("steps must contain 5-30 entries")
    if not any(step["type"] == "speech" for step in steps):
        issues.append("steps require at least one speech")
    if not any(step["type"] == "reveal" for step in steps):
        issues.append("steps require at least one reveal")
    if not any(step["type"] == "speech" and "?" in step["text"] for step in steps):
        issues.append("at least one speech must pose a question ending with ?")
    if not any(line.get("style") == "question" for line in lines):
        issues.append("lines require one style=question entry")
    selectors = {quote["selector"] for quote in context.get("source_quotes") or []}
    refs = spec.get("source_refs")
    if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
        issues.append("source_refs must be a list of selector strings")
    else:
        if selectors and not 1 <= len(refs) <= 4:
            issues.append("source_refs must contain 1-4 provided selectors")
        if not set(refs) <= selectors and refs:
            issues.append("source_refs must be copied from source_quotes selectors")
    for line in lines:
        if line["type"] == "text":
            for part in line["parts"]:
                if re.search(r"[<>]", part):
                    issues.append(f"line {line['id']} text parts must not contain markup")
                    break
    return list(dict.fromkeys(issues))


def request_payload(system_prompt: str, context: dict) -> dict:
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "Guided board input:\n" + _json(context)},
        ],
        "response_format": {"type": "json_object"},
        "thinking": {"type": "disabled"},
        "max_tokens": MAX_TOKENS,
    }


def _read_cache(path: Path, fingerprint: str, context: dict, validator) -> dict | None:
    if not path.exists():
        return None
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    record = stored.get("result") if isinstance(stored, dict) else None
    if not isinstance(record, dict) or stored.get("checksum") != _sha(_json([fingerprint, record])):
        return None
    if record.get("target") != context["kp"]["target"] or record.get("model") != MODEL:
        return None
    usage = record.get("usage")
    if not isinstance(usage, list) or len(usage) != 2:
        return None
    if validator(record.get("spec"), context):
        return None
    return record


def generate(course: dict, target: str, out_dir: str | Path, *, post=None) -> dict:
    """Generate and validate one guided-board spec candidate for a KP."""
    return generate_validated(build_context(course, target), out_dir, prompt_path=PROMPT_PATH,
                              source_sha=(course.get("source") or {}).get("sha256", ""),
                              validator=validate_candidate, post=post)


def generate_validated(context: dict, out_dir: str | Path, *, prompt_path: str, source_sha: str,
                       validator, label="guided-board", post=None) -> dict:
    """Share provider configuration, accounting and cache checks across authoring DSLs."""
    target = context["kp"]["target"]
    base = os.getenv("LLM_BASE_URL", "").rstrip("/")
    key = os.getenv("LLM_API_KEY", "").strip()
    if not key or not base.startswith("https://") or os.getenv("LLM_MODEL") != MODEL:
        raise ValueError("LLM_configuration_required")
    system_prompt = read_prompt(prompt_path)
    payload = request_payload(system_prompt, context)
    if label != "guided-board":
        payload["messages"][1]["content"] = label + " input:\n" + _json(context)
    out = Path(out_dir)
    cache = out / "cache"
    ledger = out / "attempts"
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    ledger.mkdir(parents=True, exist_ok=True, mode=0o700)
    spent = sum(json.loads(path.read_text(encoding="utf-8"))["peak_cny"] for path in ledger.glob("*.json"))
    fingerprint = _sha(_json([base, source_sha, payload]))
    path = cache / (fingerprint + ".json")
    cached = _read_cache(path, fingerprint, context, validator)
    if cached is not None:
        return {"status": "generated", **cached, "cached": True}
    send = post or httpx.post
    messages = list(payload["messages"])
    last_errors = ["generation_failed"]
    for attempt in range(1, ATTEMPTS + 1):
        request = dict(payload, messages=messages)
        input_bound = max(1024, math.ceil(len(_json(messages).encode("utf-8")) / 2))
        reserve = estimate(input_bound, MAX_TOKENS)
        if spent + reserve > LIMIT:
            last_errors = ["budget_exceeded"]
            break
        record_path = ledger / (uuid4().hex + ".json")
        audit = {"target": target, "attempt": attempt, "fingerprint": fingerprint,
                 "peak_cny": reserve, "status": "reserved"}
        _save(record_path, audit)
        spec = None
        raw = None
        issues: list[str] | None = None
        try:
            response = send(base + "/chat/completions",
                            headers={"Authorization": "Bearer " + key}, json=request, timeout=60)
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
            if spent + audit["peak_cny"] > LIMIT:
                raise Blocked("budget_exceeded")
            choice = body["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise Blocked("incomplete")
            raw = choice["message"]["content"]
            try:
                spec = json.loads(raw)
            except (TypeError, ValueError):
                spec = None
                issues = ["response is not valid JSON"]
            if issues is None:
                issues = validator(spec, context)
            if issues:
                audit["status"] = "invalid"
                audit["errors"] = issues[:12]
                last_errors = issues[:12]
                spec = None
            else:
                audit["status"] = "ok"
        except Blocked as exc:
            code = str(exc) if re.fullmatch(r"[a-zA-Z0-9_:/-]{1,80}", str(exc)) else "blocked"
            audit["status"] = code
            last_errors = [code]
        except Exception as exc:  # noqa: BLE001
            spec = None
            audit["status"] = type(exc).__name__
            last_errors = [type(exc).__name__]
        finally:
            _save(record_path, audit)
        spent += audit.get("peak_cny", reserve)
        if spec is not None:
            result = dict(spec=spec, model=MODEL, usage=audit.get("usage"), target=target)
            _save(path, dict(result=result, checksum=_sha(_json([fingerprint, result]))))
            return {"status": "generated", **result}
        if raw is not None and issues:
            messages = payload["messages"] + [
                {"role": "assistant", "content": raw},
                {"role": "user", "content": f"That JSON was rejected by the {label} validator:\n- "
                 + "\n- ".join(issues[:8]) + "\nReturn the complete corrected JSON object only."},
            ]
        elif issues:
            messages = payload["messages"] + [
                {"role": "user", "content": "Your previous response was not valid JSON. Return only the JSON object."}
            ]
    return {"status": "fallback", "errors": last_errors}


class GuidedBoardStore:
    """Append-only spec revisions with reviewer approvals; SQLite-backed."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS guided_specs(
                    revision TEXT PRIMARY KEY, kp_key TEXT NOT NULL, spec TEXT NOT NULL,
                    checksum TEXT NOT NULL, created_at INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS guided_spec_approvals(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, revision TEXT NOT NULL,
                    reviewer TEXT NOT NULL, created_at INTEGER NOT NULL);
            """)

    @staticmethod
    def _spec_json(spec: dict) -> str:
        return _json(spec)

    @staticmethod
    def _revision(kp_key: str, spec_json: str) -> str:
        return _sha(_json([kp_key, spec_json]))

    @staticmethod
    def _checksum(kp_key: str, revision: str, spec_json: str) -> str:
        return _sha(_json([kp_key, revision, spec_json]))

    _validate = staticmethod(guided.validate_spec)

    def submit(self, kp_key: str, spec: dict) -> str:
        if not isinstance(kp_key, str) or not kp_key.strip():
            raise ValueError("invalid_kp_key")
        self._validate(spec)
        spec_json = self._spec_json(spec)
        revision = self._revision(kp_key, spec_json)
        checksum = self._checksum(kp_key, revision, spec_json)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            row = conn.execute("SELECT kp_key, spec, checksum FROM guided_specs WHERE revision=?",
                               (revision,)).fetchone()
            if row is None:
                conn.execute("INSERT INTO guided_specs VALUES(?,?,?,?,?)",
                             (revision, kp_key, spec_json, checksum, int(time.time() * 1000)))
            elif row != (kp_key, spec_json, checksum):
                raise ValueError("spec_corrupt")
        return revision

    def _load_row(self, conn: sqlite3.Connection, revision: str) -> tuple[str, str, str]:
        row = conn.execute("SELECT kp_key, spec, checksum FROM guided_specs WHERE revision=?",
                           (revision,)).fetchone()
        if row is None:
            raise ValueError("unknown_revision")
        kp_key, spec_json, checksum = row
        if checksum != self._checksum(kp_key, revision, spec_json):
            raise ValueError("spec_corrupt")
        return kp_key, spec_json, checksum

    def get(self, revision: str) -> dict:
        with closing(sqlite3.connect(self.path)) as conn:
            kp_key, spec_json, _ = self._load_row(conn, revision)
        return {"revision": revision, "kp_key": kp_key, "spec": json.loads(spec_json)}

    def approve(self, revision: str, reviewer: str) -> bool:
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("reviewer_required")
        with closing(sqlite3.connect(self.path)) as conn, conn:
            self._load_row(conn, revision)
            conn.execute("INSERT INTO guided_spec_approvals(revision, reviewer, created_at) VALUES(?,?,?)",
                         (revision, reviewer.strip(), int(time.time() * 1000)))
        return True

    def latest_approved(self, kp_key: str) -> dict | None:
        with closing(sqlite3.connect(self.path)) as conn:
            row = conn.execute("""SELECT s.revision, s.kp_key, s.spec, a.reviewer
                FROM guided_spec_approvals a JOIN guided_specs s ON s.revision=a.revision
                WHERE s.kp_key=? ORDER BY a.id DESC LIMIT 1""", (kp_key,)).fetchone()
            if row is None:
                return None
            revision, stored_key, spec_json, reviewer = row
            if stored_key != kp_key or self._load_row(conn, revision)[1] != spec_json:
                raise ValueError("spec_corrupt")
        return {"revision": revision, "kp_key": kp_key, "spec": json.loads(spec_json), "reviewer": reviewer}
