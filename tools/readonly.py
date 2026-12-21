"""只读工具 + 安全执行管道（M1a bounded tool slice）。

工具只从 `equation` + `knowledge_point`（讲义公式/公式表）读取公式，
绝不读取 `item_version` / `answer` / `answer_spec` / 学生数据。

管道顺序（`execute_tool`）：
    Trace → Allowlist → Schema validation → Timeout → Tool call

任何一步失败都返回 `ToolResult(ok=False, error_code=...)`，不抛异常；
trace 事件只记录工具名、参数 hash/键名、结果计数等元数据，不记录 prompt 原文、
工具参数原文、学生 PII 或题目答案。
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import math
import os
import re
import sqlite3
import time
import unicodedata
import urllib.parse
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Mapping

TraceSink = Callable[[dict[str, Any]], None]

DEFAULT_TOOL_NAME = "lookup_formula"
DEFAULT_ALLOWLIST: frozenset[str] = frozenset({DEFAULT_TOOL_NAME})
MAX_RESULTS_CAP = 20
DEFAULT_MAX_RESULTS = 5
MAX_TOPIC_LEN = 200

# OpenAI function-calling schema（所有 prompt/tool 定义集中在这里）。
TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    DEFAULT_TOOL_NAME: {
        "name": DEFAULT_TOOL_NAME,
        "description": (
            "Read-only lookup of grounded Leaving Cert physics formulas from the "
            "chapter formula sheet / knowledge-point equations. Call only when the "
            "current explanation segment needs a formula that is not already in the "
            "provided material. Never use for practice answers or student answers."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": MAX_TOPIC_LEN,
                    "description": (
                        "Short topic, formula symbol or keyword, e.g. 'electrical power', "
                        "'R = V/I', 'energy kWh', 'efficiency'."
                    ),
                }
            },
            "required": ["topic"],
            "additionalProperties": False,
        },
    }
}


@dataclass
class ToolContext:
    """一次工具调用的上下文与数据源（只读）。"""

    trace_id: str | None = None
    thread_id: str | None = None
    lesson_session_id: int | None = None
    kp_id: int | None = None
    trace_sink: TraceSink | None = None
    # 数据源优先级：conn > repos > db_path > fallback_equations。
    repos: Any = None
    db_path: str | Path | None = None
    conn: sqlite3.Connection | None = None
    # 当没有数据库连接时的最小材料兜底（仅当前 KP 的 equations）。
    fallback_equations: list[dict[str, Any]] | None = None
    fallback_kp: dict[str, Any] | None = None
    max_results: int = DEFAULT_MAX_RESULTS


@dataclass(frozen=True)
class ToolResult:
    """工具执行结果；ok=False 时带 error_code/error。"""

    ok: bool
    name: str
    data: Any = None
    error_code: str | None = None
    error: str | None = None
    elapsed_ms: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "name": self.name,
            "data": self.data,
            "error_code": self.error_code,
            "error": self.error,
            "elapsed_ms": self.elapsed_ms,
        }


# ---------------------------------------------------------------------------
# 上下文 / trace helpers
# ---------------------------------------------------------------------------


def _ctx_get(ctx: Any, key: str, default: Any = None) -> Any:
    if ctx is None:
        return default
    if isinstance(ctx, Mapping):
        return ctx.get(key, default)
    return getattr(ctx, key, default)


def _as_tool_context(
    ctx: Any,
    *,
    trace_sink: TraceSink | None = None,
    repos: Any = None,
    db_path: str | Path | None = None,
    conn: sqlite3.Connection | None = None,
    fallback_equations: list[dict[str, Any]] | None = None,
    fallback_kp: dict[str, Any] | None = None,
    max_results: int | None = None,
) -> ToolContext:
    if isinstance(ctx, ToolContext):
        base = replace(ctx)
    else:
        base = ToolContext(
            trace_id=_ctx_get(ctx, "trace_id"),
            thread_id=_ctx_get(ctx, "thread_id"),
            lesson_session_id=_ctx_get(ctx, "lesson_session_id"),
            kp_id=_ctx_get(ctx, "kp_id"),
            trace_sink=_ctx_get(ctx, "trace_sink"),
            repos=_ctx_get(ctx, "repos"),
            db_path=_ctx_get(ctx, "db_path"),
            conn=_ctx_get(ctx, "conn"),
            fallback_equations=_ctx_get(ctx, "fallback_equations"),
            fallback_kp=_ctx_get(ctx, "fallback_kp"),
            max_results=_ctx_get(ctx, "max_results", DEFAULT_MAX_RESULTS)
            or DEFAULT_MAX_RESULTS,
        )
    if trace_sink is not None:
        base.trace_sink = trace_sink
    if repos is not None:
        base.repos = repos
    if db_path is not None:
        base.db_path = db_path
    if conn is not None:
        base.conn = conn
    if fallback_equations is not None:
        base.fallback_equations = fallback_equations
    if fallback_kp is not None:
        base.fallback_kp = fallback_kp
    if max_results is not None:
        base.max_results = max_results
    try:
        base.max_results = max(1, min(MAX_RESULTS_CAP, int(base.max_results)))
    except (TypeError, ValueError):
        base.max_results = DEFAULT_MAX_RESULTS
    return base


def _sha12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:12]


def _emit(ctx: ToolContext, event: dict[str, Any]) -> None:
    sink = ctx.trace_sink
    if sink is None:
        return
    try:
        sink(event)
    except Exception:
        # trace sink 失败不影响工具结果/教学流程。
        pass


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


# ---------------------------------------------------------------------------
# lookup_formula（只读 SQLite：equation + knowledge_point）
# ---------------------------------------------------------------------------


DEFAULT_DB_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "ch23.sqlite"
)

# 少量关键词扩展，帮助模型用自然主题词命中公式（仍只做子串/符号匹配）。
_SYNONYMS: dict[str, tuple[str, ...]] = {
    "ohm": ("resistance", "v/i"),
    "ohms": ("resistance", "v/i"),
    "resistance": ("v/i",),
    "power": ("vi", "i²r", "v²/r"),
    "watt": ("power",),
    "watts": ("power",),
    "heat": ("i²rt", "i²r"),
    "heating": ("heat", "i²r"),
    "joule": ("heat",),
    "kwh": ("energy", "kilowatt"),
    "kilowatt": ("kwh", "energy"),
    "efficiency": ("useful", "input"),
    "transmission": ("loss", "grid"),
    "loss": ("ploss", "transmission"),
    "cable": ("transmission", "loss"),
    "water": ("mcδt", "e_water"),
    "mcδt": ("water",),
    "energy": ("kwh", "pt"),
    "current": ("i",),
    "voltage": ("v",),
}


def _normalize_query(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text or "")).strip().lower()
    value = value.replace("−", "-").replace("–", "-").replace("—", "-")
    value = value.replace("×", "x").replace("·", "x").replace("⋅", "x")
    return re.sub(r"\s+", " ", value)


def _query_tokens(text: str) -> list[str]:
    lowered = _normalize_query(text)
    tokens = re.findall(r"[a-z0-9Ͱ-Ͽ²³⁰¹⁴⁵⁶⁷⁸⁹]+", lowered)
    result: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        if token and token not in seen:
            seen.add(token)
            result.append(token)
        for expanded in _SYNONYMS.get(token, ()):
            exp = _normalize_query(expanded)
            if exp and exp not in seen:
                seen.add(exp)
                result.append(exp)
    return result


def _split_formulas(body: str) -> list[str]:
    lines = []
    for raw in str(body or "").splitlines():
        line = raw.strip()
        if line:
            lines.append(line)
    return lines


def _extract_symbols(body: str) -> list[str]:
    symbols: list[str] = []
    for line in _split_formulas(body):
        left = line.split("=", 1)[0].strip()
        if not left:
            continue
        match = re.match(r"[A-Za-zΔ][A-Za-z0-9_{}Δ]*(?:\s*\([^)]*\))?", left)
        if match:
            symbol = match.group(0).replace(" ", "")
            if symbol and symbol not in symbols:
                symbols.append(symbol)
    return symbols


def _fallback_rows(ctx: ToolContext) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    kp = ctx.fallback_kp if isinstance(ctx.fallback_kp, dict) else {}
    for index, raw in enumerate(ctx.fallback_equations or []):
        if not isinstance(raw, Mapping):
            continue
        body = str(
            raw.get("body")
            or raw.get("plain")
            or raw.get("text")
            or raw.get("latex")
            or ""
        )
        if not body.strip():
            continue
        kp_id = raw.get("knowledge_point_id") or raw.get("kp_id") or kp.get("id")
        rows.append(
            {
                "equation_id": raw.get("id") or raw.get("equation_id") or index + 1,
                "knowledge_point_id": kp_id,
                "equation_code": raw.get("code") or raw.get("equation_code"),
                "ordinal": raw.get("ordinal") or index + 1,
                "format": raw.get("format", 0),
                "body": body,
                "plain": raw.get("plain") or raw.get("text") or body,
                "alt_text": raw.get("alt_text") or raw.get("title"),
                "kp_title": raw.get("kp_title") or kp.get("title") or "",
                "kp_anchor": raw.get("kp_anchor") or kp.get("anchor") or "",
                "kp_code": raw.get("kp_code") or kp.get("code") or "",
                "is_teachable": raw.get("is_teachable", kp.get("is_teachable", 1)),
            }
        )
    return rows


def _load_equation_rows(
    ctx: ToolContext,
) -> tuple[list[dict[str, Any]], str]:
    """只读加载公式行；返回 (rows, source_label)。连接出错时回退到材料。"""
    conn = ctx.conn
    close_after = False
    if conn is None and ctx.repos is not None:
        conn = getattr(ctx.repos, "conn", None)
        if conn is None:
            content = getattr(ctx.repos, "content", None)
            conn = getattr(content, "conn", None)
    if conn is None:
        raw_path = (
            ctx.db_path
            or os.environ.get("LLM_TOOL_DB_PATH")
            or os.environ.get("AIT_DB_PATH")
            or DEFAULT_DB_PATH
        )
        path = Path(str(raw_path))
        if str(raw_path) != ":memory:" and not path.is_file():
            return _fallback_rows(ctx), "material:equations"
        try:
            if str(raw_path) == ":memory:":
                conn = sqlite3.connect(":memory:")
            else:
                quoted = urllib.parse.quote(str(path.resolve()))
                conn = sqlite3.connect(f"file:{quoted}?mode=ro", uri=True)
                close_after = True
            conn.row_factory = sqlite3.Row
        except sqlite3.Error:
            return _fallback_rows(ctx), "material:equations"
    try:
        cur = conn.execute(
            "SELECT e.id AS equation_id, e.knowledge_point_id, "
            "e.code AS equation_code, e.ordinal, e.format, e.body, e.plain, "
            "e.alt_text, kp.title AS kp_title, kp.anchor AS kp_anchor, "
            "kp.code AS kp_code, kp.is_teachable "
            "FROM equation e JOIN knowledge_point kp "
            "ON kp.id = e.knowledge_point_id "
            "ORDER BY e.id"
        )
        rows = [dict(row) for row in cur.fetchall()]
        return rows, "sqlite:equation"
    except sqlite3.Error:
        return _fallback_rows(ctx), "material:equations"
    finally:
        if close_after and conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _score_row(row: dict[str, Any], query: str, tokens: list[str]) -> float:
    body = str(row.get("body") or row.get("plain") or "")
    plain = str(row.get("plain") or "")
    alt = str(row.get("alt_text") or "")
    kp_title = str(row.get("kp_title") or "")
    kp_anchor = str(row.get("kp_anchor") or "")
    code = str(row.get("equation_code") or "")
    kp_code = str(row.get("kp_code") or "")
    haystack = _normalize_query(
        " ".join([body, plain, alt, kp_title, kp_anchor, code, kp_code])
    )
    compact_hay = re.sub(r"\s+", "", haystack)
    compact_query = re.sub(r"\s+", "", query)
    score = 0.0
    if len(compact_query) >= 2 and compact_query in compact_hay:
        score += 20.0
    hay_tokens = set(
        re.findall(r"[a-z0-9Ͱ-Ͽ²³⁰¹⁴⁵⁶⁷⁸⁹]+", haystack)
    )
    hay_symbols = set(_extract_symbols(body))
    for token in tokens:
        if len(token) >= 2:
            if token in compact_hay:
                score += 4.0
            elif token in hay_tokens:
                score += 3.0
        else:
            if token in hay_tokens or token in {s.lower() for s in hay_symbols}:
                score += 1.5
    if score > 0 and int(row.get("is_teachable", 1) or 0) == 0:
        # 公式表（formula-sheet）作为 grounding 来源优先。
        score += 0.5
    return score


def lookup_formula(
    topic: str,
    *,
    repos: Any = None,
    db_path: str | Path | None = None,
    conn: sqlite3.Connection | None = None,
    fallback_equations: list[dict[str, Any]] | None = None,
    fallback_kp: dict[str, Any] | None = None,
    max_results: int = DEFAULT_MAX_RESULTS,
) -> dict[str, Any]:
    """按主题/符号/关键词只读查询教材公式。

    数据只来自 `equation` + `knowledge_point`（或传入的 fallback equations），
    不读取题库答案/学生数据。返回结构化结果，最多 `max_results` 条。
    """
    query = _normalize_query(topic)
    try:
        limit = max(1, min(MAX_RESULTS_CAP, int(max_results)))
    except (TypeError, ValueError):
        limit = DEFAULT_MAX_RESULTS
    if not query:
        return {
            "topic": "",
            "results": [],
            "count": 0,
            "truncated": False,
            "source": "none",
            "grounded": False,
        }
    ctx = ToolContext(
        repos=repos,
        db_path=db_path,
        conn=conn,
        fallback_equations=fallback_equations,
        fallback_kp=fallback_kp,
        max_results=limit,
    )
    rows, source = _load_equation_rows(ctx)
    tokens = _query_tokens(topic)
    ranked: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        score = _score_row(row, query, tokens)
        if score <= 0:
            continue
        body = str(row.get("body") or row.get("plain") or "")
        formulas = _split_formulas(body)
        kp_id = row.get("knowledge_point_id")
        result = {
            "equation_id": row.get("equation_id"),
            "code": row.get("equation_code"),
            "topic": row.get("alt_text") or row.get("kp_title") or "",
            "text": body,
            "plain": row.get("plain") or body,
            "latex": body if int(row.get("format", 0) or 0) == 1 else None,
            "format": int(row.get("format", 0) or 0),
            "formulas": formulas,
            "symbols": _extract_symbols(body),
            "kp": {
                "id": kp_id,
                "title": row.get("kp_title") or "",
                "anchor": row.get("kp_anchor") or "",
            },
            "source_refs": [
                {
                    "type": "equation",
                    "id": row.get("equation_id"),
                    "code": row.get("equation_code"),
                    "kp_id": kp_id,
                    "kp_title": row.get("kp_title") or "",
                }
            ],
        }
        ranked.append((score, result))
    ranked.sort(
        key=lambda item: (
            -item[0],
            int(item[1].get("equation_id") or 0),
        )
    )
    matched = [item[1] for item in ranked]
    results = matched[:limit]
    return {
        "topic": str(topic).strip(),
        "results": results,
        "count": len(results),
        "truncated": len(matched) > limit,
        "source": source,
        "grounded": bool(results),
    }


# ---------------------------------------------------------------------------
# Tool registry + executor pipeline
# ---------------------------------------------------------------------------


def _lookup_formula_impl(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    return lookup_formula(
        topic=args["topic"],
        repos=ctx.repos,
        db_path=ctx.db_path,
        conn=ctx.conn,
        fallback_equations=ctx.fallback_equations,
        fallback_kp=ctx.fallback_kp,
        max_results=ctx.max_results,
    )


TOOL_REGISTRY: dict[str, Callable[[dict[str, Any], ToolContext], Any]] = {
    DEFAULT_TOOL_NAME: _lookup_formula_impl,
}


def openai_tool_definitions(
    names: list[str] | tuple[str, ...] | None = None,
    *,
    allowlist: frozenset[str] | set[str] = DEFAULT_ALLOWLIST,
) -> list[dict[str, Any]]:
    """生成 OpenAI chat/completions `tools` 参数（默认只暴露 allowlist 内工具）。"""
    selected = list(names) if names is not None else sorted(allowlist)
    tools: list[dict[str, Any]] = []
    for name in selected:
        schema = TOOL_SCHEMAS.get(name)
        if schema is None:
            continue
        tools.append({"type": "function", "function": schema})
    return tools


def _validate_args(
    schema: dict[str, Any], args: Any
) -> tuple[dict[str, Any] | None, str | None]:
    params = schema.get("parameters") or {}
    if not isinstance(args, dict):
        return None, "arguments 必须是 JSON object"
    properties = params.get("properties") or {}
    required = params.get("required") or []
    for key in required:
        if key not in args:
            return None, f"缺少必填参数：{key}"
    if params.get("additionalProperties") is False:
        extra = sorted(set(args) - set(properties))
        if extra:
            return None, f"不允许的额外参数：{', '.join(extra)}"
    for key, value in args.items():
        spec = properties.get(key)
        if not isinstance(spec, dict):
            continue
        expected_type = spec.get("type")
        if expected_type == "string":
            if not isinstance(value, str):
                return None, f"参数 {key} 必须是 string"
            if len(value.strip()) < int(spec.get("minLength", 0) or 0):
                return None, f"参数 {key} 不能为空"
            if len(value) > int(spec.get("maxLength", 10_000) or 10_000):
                return None, f"参数 {key} 超过最大长度"
        elif expected_type == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                return None, f"参数 {key} 必须是 integer"
        elif expected_type == "number":
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
            ):
                return None, f"参数 {key} 必须是 number"
        elif expected_type == "boolean":
            if not isinstance(value, bool):
                return None, f"参数 {key} 必须是 boolean"
    return dict(args), None


def execute_tool(
    name: str,
    args: Any,
    ctx: Any = None,
    *,
    allowlist: frozenset[str] | set[str] = DEFAULT_ALLOWLIST,
    timeout_s: float = 1.0,
    registry: Mapping[str, Callable[[dict[str, Any], ToolContext], Any]] | None = None,
    trace_sink: TraceSink | None = None,
    repos: Any = None,
    db_path: str | Path | None = None,
    conn: sqlite3.Connection | None = None,
    fallback_equations: list[dict[str, Any]] | None = None,
    fallback_kp: dict[str, Any] | None = None,
    max_results: int | None = None,
) -> ToolResult:
    """有界只读工具执行器：Trace → Allowlist → Schema → Timeout → Tool。

    - 未知/未授权工具 → error_code="tool_denied" + `tool_denied` trace；
    - 参数 schema 不合法 → error_code="invalid_args" + `tool_error` trace；
    - 超时 → error_code="timeout"；工具异常 → error_code="tool_error"；
    - 任何异常都不逃逸出本函数。
    """
    started = time.perf_counter()
    tool_name = name if isinstance(name, str) else str(name)
    tool_ctx = _as_tool_context(
        ctx,
        trace_sink=trace_sink,
        repos=repos,
        db_path=db_path,
        conn=conn,
        fallback_equations=fallback_equations,
        fallback_kp=fallback_kp,
        max_results=max_results,
    )
    impls: Mapping[str, Callable[[dict[str, Any], ToolContext], Any]] = (
        registry if registry is not None else TOOL_REGISTRY
    )
    args_keys: list[str] = []
    if isinstance(args, Mapping):
        args_keys = sorted(str(key) for key in args.keys())
    try:
        args_hash = _sha12(
            json.dumps(args, ensure_ascii=False, sort_keys=True, default=str)
        )
    except Exception:
        args_hash = _sha12(repr(args))

    # 1) Trace：先记 tool_call（不含原始参数/内容）。
    _emit(
        tool_ctx,
        {
            "type": "tool_call",
            "trace_id": tool_ctx.trace_id,
            "tool": tool_name,
            "args_hash": args_hash,
            "args_keys": args_keys,
            "kp_id": tool_ctx.kp_id,
        },
    )

    # 2) Allowlist：未知/未授权一律拒绝。
    if (
        not tool_name
        or tool_name not in allowlist
        or tool_name not in impls
        or tool_name not in TOOL_SCHEMAS
    ):
        reason = "unknown_tool" if (tool_name not in impls or tool_name not in TOOL_SCHEMAS) else "not_allowlisted"
        message = f"工具不可用：{tool_name or '<empty>'}（{reason}）"
        _emit(
            tool_ctx,
            {
                "type": "tool_denied",
                "trace_id": tool_ctx.trace_id,
                "tool": tool_name,
                "reason": reason,
                "error_code": "tool_denied",
                "kp_id": tool_ctx.kp_id,
            },
        )
        return ToolResult(
            ok=False,
            name=tool_name,
            error_code="tool_denied",
            error=message,
            elapsed_ms=_elapsed_ms(started),
        )

    # 3) Schema validation。
    schema = TOOL_SCHEMAS[tool_name]
    validated, validation_error = _validate_args(schema, args)
    if validated is None:
        message = validation_error or "工具参数不合法"
        _emit(
            tool_ctx,
            {
                "type": "tool_error",
                "trace_id": tool_ctx.trace_id,
                "tool": tool_name,
                "stage": "schema",
                "error_code": "invalid_args",
                "error": message[:200],
                "kp_id": tool_ctx.kp_id,
            },
        )
        return ToolResult(
            ok=False,
            name=tool_name,
            error_code="invalid_args",
            error=message,
            elapsed_ms=_elapsed_ms(started),
        )

    # 4) Timeout + 5) Tool call。
    try:
        timeout = float(timeout_s)
    except (TypeError, ValueError):
        timeout = 1.0
    if not math.isfinite(timeout) or timeout < 0:
        timeout = 1.0
    impl = impls[tool_name]
    executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    future = executor.submit(impl, validated, tool_ctx)
    try:
        try:
            data = future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            message = f"工具超时（>{timeout:g}s）：{tool_name}"
            _emit(
                tool_ctx,
                {
                    "type": "tool_error",
                    "trace_id": tool_ctx.trace_id,
                    "tool": tool_name,
                    "stage": "timeout",
                    "error_code": "timeout",
                    "error": message[:200],
                    "kp_id": tool_ctx.kp_id,
                },
            )
            return ToolResult(
                ok=False,
                name=tool_name,
                error_code="timeout",
                error=message,
                elapsed_ms=_elapsed_ms(started),
            )
        except Exception as exc:  # noqa: BLE001 - 工具异常不得逃逸
            message = f"工具执行失败：{tool_name}（{type(exc).__name__}）"
            _emit(
                tool_ctx,
                {
                    "type": "tool_error",
                    "trace_id": tool_ctx.trace_id,
                    "tool": tool_name,
                    "stage": "tool",
                    "error_code": "tool_error",
                    "error": message[:200],
                    "kp_id": tool_ctx.kp_id,
                },
            )
            return ToolResult(
                ok=False,
                name=tool_name,
                error_code="tool_error",
                error=message,
                elapsed_ms=_elapsed_ms(started),
            )
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    elapsed = _elapsed_ms(started)
    result_count: int | None = None
    kp_ids: list[int] = []
    if isinstance(data, Mapping):
        raw_count = data.get("count")
        if isinstance(raw_count, int) and not isinstance(raw_count, bool):
            result_count = raw_count
        elif isinstance(data.get("results"), list):
            result_count = len(data["results"])
        for item in data.get("results") or []:
            if not isinstance(item, Mapping):
                continue
            kp = item.get("kp")
            kp_id = kp.get("id") if isinstance(kp, Mapping) else None
            if isinstance(kp_id, int) and not isinstance(kp_id, bool) and kp_id not in kp_ids:
                kp_ids.append(kp_id)
    _emit(
        tool_ctx,
        {
            "type": "tool_result",
            "trace_id": tool_ctx.trace_id,
            "tool": tool_name,
            "ok": True,
            "result_count": result_count,
            "kp_ids": kp_ids,
            "elapsed_ms": elapsed,
            "kp_id": tool_ctx.kp_id,
        },
    )
    return ToolResult(
        ok=True,
        name=tool_name,
        data=data,
        elapsed_ms=elapsed,
    )
