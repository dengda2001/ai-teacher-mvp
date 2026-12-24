"""T7 Eval harness：YAML 案例、确定性 scenario runner、指标汇总与 CLI。

用法：
    .venv/bin/python -m app.eval
    .venv/bin/python -m app.eval --case grader_numeric_multifield --verbose
    .venv/bin/python -m app.eval --tag graph --json-out /tmp/eval.json
    .venv/bin/python -m app.eval --live --tag live

设计：
- 案例 source of truth 在 evals/cases/*.yaml；YAML 只声明 scenario + params + 声明式 expect，
  不允许内联 Python。
- 每个 case 使用独立临时 SQLite（由 app.seed.seed_ch23 生成的模板复制而来）和固定时钟；
  不写 data/，不写仓库 trace.jsonl。
- 指标 honest：失败案例计入分母；只有 expect 非空且全部通过才 PASS；成本字段为 RMB
  （cost_rmb，兼容旧 cost_usd），缺失时计入 unknown 而不是伪造 0。
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import glob
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Iterable

import yaml
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from api import config as api_config
from api.app import create_app
from app.seed import CHAPTER_CODE, seed_ch23
from domain.enums import (
    KPStatus,
    MemoryKind,
    MemorySource,
    MemoryStatus,
)
from infra.sqlite import open_store
from llm import (
    LLMError,
    LLMGateway,
    LLMGrader,
    LLMPlanner,
    LLMRequest,
    LLMResponse,
    LLMTeacher,
    ToolCall,
    build_llm_components,
)
from llm.types import LLMUsage
from runtime.teaching.contracts import Explanation, GradeResult, RunContext
from runtime.teaching.graph import GraphDeps, build_graph
from runtime.teaching.hints import generate_hint, hint_leaks_answer
from tools import ToolContext

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASES_GLOB = "evals/cases/*.yaml"

FIXED_NOW_MS = 2_000_000_000_000
TENANT_ID = 1
STUDENT_ID = 2
CHAPTER_ID = 1
PRODUCT_ID = 1

CASE_FIELDS = {
    "id",
    "name",
    "category",
    "tags",
    "description",
    "mode",
    "scenario",
    "params",
    "expect",
    "weight",
    "failure_class",
}
FAILURE_CLASS_VALUES = {"retry", "timeout_fallback", "cost_cap", "tool_denied", "none"}

CHECK_VALUE_REQUIRED = {
    "equals",
    "not_equals",
    "contains",
    "not_contains",
    "in",
    "not_in",
    "gte",
    "lte",
    "gt",
    "lt",
    "len_equals",
    "len_gte",
    "len_lte",
    "matches",
}
CHECK_NAMES = CHECK_VALUE_REQUIRED | {"is_true", "is_false", "is_none", "not_none"}


class EvalCaseError(ValueError):
    """案例 YAML 校验/加载错误。"""


class EvalScenarioError(RuntimeError):
    """Scenario 执行过程中的可预期失败。"""


class EvalPathError(KeyError):
    """断言路径在 observation 中不存在。"""


# ---------------------------------------------------------------------------
# 数据结构 + scenario 注册表
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ExpectCheck:
    check: str
    path: str
    value: Any = None
    label: str | None = None


@dataclass(frozen=True)
class EvalCase:
    id: str
    name: str
    category: str
    tags: tuple[str, ...]
    description: str
    mode: str
    scenario: str
    params: dict[str, Any]
    expect: tuple[ExpectCheck, ...]
    weight: float = 1.0
    failure_class: str | None = None
    source: str = ""


@dataclass(frozen=True)
class ScenarioSpec:
    name: str
    fn: Callable[[EvalCase, "EvalContext"], dict[str, Any]]
    live: bool = False


SCENARIOS: dict[str, ScenarioSpec] = {}


def scenario(name: str, *, live: bool = False):
    def deco(fn: Callable[[EvalCase, EvalContext], dict[str, Any]]):
        if name in SCENARIOS:
            raise RuntimeError(f"duplicate scenario: {name}")
        SCENARIOS[name] = ScenarioSpec(name=name, fn=fn, live=live)
        return fn

    return deco


@dataclass
class EvalContext:
    case: EvalCase
    workdir: Path
    db_path: Path
    trace_events: list[dict[str, Any]] = field(default_factory=list)

    def trace_sink(self, event: dict[str, Any]) -> None:
        if isinstance(event, dict):
            self.trace_events.append(dict(event))

    def store(self):
        return open_store(self.db_path)


# ---------------------------------------------------------------------------
# YAML 加载 + schema 校验
# ---------------------------------------------------------------------------


def _validate_check(raw: Any, *, where: str) -> ExpectCheck:
    if not isinstance(raw, dict):
        raise EvalCaseError(f"{where}: expect 条目必须是 mapping")
    unknown = set(raw) - {"check", "path", "value", "label"}
    if unknown:
        raise EvalCaseError(f"{where}: 未知字段 {sorted(unknown)}")
    check = raw.get("check")
    if not isinstance(check, str) or check not in CHECK_NAMES:
        raise EvalCaseError(f"{where}: 未知 check {check!r}")
    path = raw.get("path")
    if not isinstance(path, str) or not path.strip():
        raise EvalCaseError(f"{where}: path 必须是非空字符串")
    if check in CHECK_VALUE_REQUIRED and "value" not in raw:
        raise EvalCaseError(f"{where}: check={check} 需要 value")
    label = raw.get("label")
    if label is not None and not isinstance(label, str):
        raise EvalCaseError(f"{where}: label 必须是字符串")
    return ExpectCheck(
        check=check,
        path=path.strip(),
        value=raw.get("value"),
        label=label,
    )


def _validate_case(entry: Any, *, filename: str, index: int) -> EvalCase:
    where = f"{filename}[{index}]"
    if not isinstance(entry, dict):
        raise EvalCaseError(f"{where}: case 必须是 mapping")
    unknown = set(entry) - CASE_FIELDS
    if unknown:
        raise EvalCaseError(f"{where}: 未知字段 {sorted(unknown)}")

    def required_str(key: str) -> str:
        value = entry.get(key)
        if not isinstance(value, str) or not value.strip():
            raise EvalCaseError(f"{where}: 缺少非空字符串字段 {key}")
        return value.strip()

    case_id = required_str("id")
    name = required_str("name")
    category = required_str("category")
    description = required_str("description")
    mode = required_str("mode")
    scenario_name = required_str("scenario")

    if mode not in ("offline", "live"):
        raise EvalCaseError(f"{where}: mode 必须是 offline/live，实际 {mode!r}")

    tags_raw = entry.get("tags")
    if not isinstance(tags_raw, list) or not all(
        isinstance(tag, str) and tag.strip() for tag in tags_raw
    ):
        raise EvalCaseError(f"{where}: tags 必须是字符串列表")
    tags = tuple(tag.strip() for tag in tags_raw)

    params_raw = entry.get("params", {})
    if params_raw is None:
        params_raw = {}
    if not isinstance(params_raw, dict):
        raise EvalCaseError(f"{where}: params 必须是 mapping")

    expect_raw = entry.get("expect")
    if not isinstance(expect_raw, list) or not expect_raw:
        raise EvalCaseError(f"{where}: expect 必须是非空列表")
    checks = tuple(
        _validate_check(item, where=f"{where}.expect[{i}]")
        for i, item in enumerate(expect_raw)
    )

    weight_raw = entry.get("weight", 1.0)
    if (
        isinstance(weight_raw, bool)
        or not isinstance(weight_raw, (int, float))
        or float(weight_raw) <= 0
    ):
        raise EvalCaseError(f"{where}: weight 必须是正数")
    weight = float(weight_raw)

    failure_class = entry.get("failure_class")
    if failure_class is not None:
        if not isinstance(failure_class, str) or failure_class not in FAILURE_CLASS_VALUES:
            raise EvalCaseError(
                f"{where}: failure_class 必须是 {sorted(FAILURE_CLASS_VALUES)} 之一"
            )

    spec = SCENARIOS.get(scenario_name)
    if spec is None:
        raise EvalCaseError(f"{where}: 未知 scenario {scenario_name!r}")
    if mode == "live" and not spec.live:
        raise EvalCaseError(
            f"{where}: scenario {scenario_name!r} 不是 live scenario，不能用于 mode=live"
        )
    if mode == "offline" and spec.live:
        raise EvalCaseError(
            f"{where}: scenario {scenario_name!r} 只能用于 mode=live"
        )

    return EvalCase(
        id=case_id,
        name=name,
        category=category,
        tags=tags,
        description=description,
        mode=mode,
        scenario=scenario_name,
        params=copy.deepcopy(params_raw),
        expect=checks,
        weight=weight,
        failure_class=failure_class,
        source=filename,
    )


def _expand_case_files(spec: str) -> list[Path]:
    base = Path(spec)
    candidates = [base] if base.is_absolute() else [Path.cwd() / base, REPO_ROOT / base]
    seen: set[Path] = set()
    for cand in candidates:
        matches: list[Path] = []
        if cand.is_dir():
            matches = sorted(
                p for p in cand.iterdir() if p.is_file() and p.suffix.lower() in (".yaml", ".yml")
            )
        elif cand.is_file():
            matches = [cand]
        else:
            pattern = str(cand)
            if any(ch in pattern for ch in "*?["):
                matches = sorted(
                    Path(p)
                    for p in glob.glob(pattern, recursive=True)
                    if Path(p).is_file() and Path(p).suffix.lower() in (".yaml", ".yml")
                )
        unique = []
        for path in matches:
            resolved = path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                unique.append(path)
        if unique:
            return unique
    return []


def load_cases(cases_spec: str | None = None) -> list[EvalCase]:
    files = _expand_case_files(cases_spec or DEFAULT_CASES_GLOB)
    if not files:
        raise EvalCaseError(
            f"没有匹配到案例文件：{cases_spec or DEFAULT_CASES_GLOB!r}"
        )
    cases: list[EvalCase] = []
    seen: dict[str, str] = {}
    for path in files:
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        except OSError as exc:
            raise EvalCaseError(f"{path}: 无法读取：{exc}") from exc
        except yaml.YAMLError as exc:
            raise EvalCaseError(f"{path}: YAML 解析失败：{exc}") from exc
        if not isinstance(raw, list):
            raise EvalCaseError(f"{path.name}: 顶层必须是 case 列表")
        if not raw:
            raise EvalCaseError(f"{path.name}: 文件不能为空列表")
        for index, entry in enumerate(raw):
            case = _validate_case(entry, filename=path.name, index=index)
            if case.id in seen:
                raise EvalCaseError(
                    f"重复 case id {case.id!r}：{seen[case.id]} 与 {path.name}"
                )
            seen[case.id] = path.name
            cases.append(case)
    return cases


def select_cases(
    cases: list[EvalCase],
    *,
    tags: Iterable[str] | None = None,
    case_ids: Iterable[str] | None = None,
    live: bool = False,
) -> list[EvalCase]:
    """按 tag/case/mode 过滤；live case 仅在 live=True 时加入。"""
    selected = list(cases)
    tag_set = {tag for tag in (tags or []) if tag}
    if tag_set:
        selected = [case for case in selected if tag_set & set(case.tags)]
    id_list = [cid for cid in (case_ids or []) if cid]
    if id_list:
        known = {case.id for case in cases}
        missing = [cid for cid in id_list if cid not in known]
        if missing:
            raise EvalCaseError(f"未知 case id：{', '.join(missing)}")
        wanted = set(id_list)
        selected = [case for case in selected if case.id in wanted]
    if not live:
        selected = [case for case in selected if case.mode == "offline"]
    return selected


# ---------------------------------------------------------------------------
# 声明式断言 DSL
# ---------------------------------------------------------------------------


def resolve_path(observation: Any, path: str) -> Any:
    current = observation
    for part in str(path).split("."):
        if isinstance(current, dict):
            if part not in current:
                raise EvalPathError(f"缺少 key {part!r}")
            current = current[part]
        elif isinstance(current, (list, tuple)):
            try:
                index = int(part)
            except ValueError as exc:
                raise EvalPathError(f"列表索引不是整数：{part!r}") from exc
            if index < 0:
                index += len(current)
            if index < 0 or index >= len(current):
                raise EvalPathError(f"列表索引越界：{part!r} (len={len(current)})")
            current = current[index]
        else:
            raise EvalPathError(f"无法在 {type(current).__name__} 上取 {part!r}")
    return current


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _values_equal(left: Any, right: Any) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    return left == right


def _apply_check(check: ExpectCheck, actual: Any) -> str | None:
    """返回 None 表示通过，否则返回失败原因。"""
    kind = check.check
    expected = check.value
    if kind == "equals":
        if not _values_equal(actual, expected):
            return f"期望 == {expected!r}，实际 {actual!r}"
        return None
    if kind == "not_equals":
        if _values_equal(actual, expected):
            return f"期望 != {expected!r}，实际 {actual!r}"
        return None
    if kind == "is_true":
        return None if actual is True else f"期望 True，实际 {actual!r}"
    if kind == "is_false":
        return None if actual is False else f"期望 False，实际 {actual!r}"
    if kind == "is_none":
        return None if actual is None else f"期望 None，实际 {actual!r}"
    if kind == "not_none":
        return None if actual is not None else "期望非 None，实际 None"
    if kind in ("contains", "not_contains"):
        if isinstance(actual, str):
            found = str(expected) in actual
        elif isinstance(actual, (list, tuple, set)):
            found = any(_values_equal(item, expected) for item in actual)
        elif isinstance(actual, dict):
            found = expected in actual
        else:
            return f"contains 不支持类型 {type(actual).__name__}"
        if kind == "contains" and not found:
            return f"期望包含 {expected!r}，实际 {actual!r}"
        if kind == "not_contains" and found:
            return f"期望不包含 {expected!r}，实际 {actual!r}"
        return None
    if kind in ("in", "not_in"):
        if not isinstance(expected, (list, tuple, set)):
            return f"{kind} 的期望值必须是列表"
        found = any(_values_equal(actual, item) for item in expected)
        if kind == "in" and not found:
            return f"期望 {actual!r} 在 {list(expected)!r} 中"
        if kind == "not_in" and found:
            return f"期望 {actual!r} 不在 {list(expected)!r} 中"
        return None
    if kind in ("gte", "lte", "gt", "lt"):
        if not _is_number(actual) or not _is_number(expected):
            return f"{kind} 需要数字，实际 {actual!r} / 期望 {expected!r}"
        comparisons = {
            "gte": actual >= expected,
            "lte": actual <= expected,
            "gt": actual > expected,
            "lt": actual < expected,
        }
        if not comparisons[kind]:
            return f"期望 {kind} {expected!r}，实际 {actual!r}"
        return None
    if kind in ("len_equals", "len_gte", "len_lte"):
        try:
            length = len(actual)
        except TypeError:
            return f"{kind} 需要可计算长度的值，实际类型 {type(actual).__name__}"
        if not _is_number(expected):
            return f"{kind} 期望值必须是数字"
        if kind == "len_equals" and length != expected:
            return f"期望 len == {expected}，实际 {length}"
        if kind == "len_gte" and length < expected:
            return f"期望 len >= {expected}，实际 {length}"
        if kind == "len_lte" and length > expected:
            return f"期望 len <= {expected}，实际 {length}"
        return None
    if kind == "matches":
        try:
            if re.search(str(expected), str(actual)) is None:
                return f"期望匹配 /{expected}/，实际 {actual!r}"
        except re.error as exc:
            return f"正则无效：{exc}"
        return None
    return f"未知 check：{kind}"


def evaluate_expectations(case: EvalCase, observation: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    for index, check in enumerate(case.expect):
        prefix = f"expect[{index}]"
        if check.label:
            prefix += f"({check.label})"
        try:
            actual = resolve_path(observation, check.path)
        except EvalPathError as exc:
            failures.append(f"{prefix} path={check.path}: {exc}")
            continue
        reason = _apply_check(check, actual)
        if reason is not None:
            failures.append(f"{prefix} {check.check} path={check.path}: {reason}")
    return failures


# ---------------------------------------------------------------------------
# 指标与 trace 成本
# ---------------------------------------------------------------------------


def event_cost_rmb(event: dict[str, Any]) -> float | None:
    """优先读 RMB 成本（cost_rmb）；兼容旧 trace/fake 的 cost_usd。"""
    if not isinstance(event, dict):
        return None
    for key in ("cost_rmb", "cost_usd"):
        raw = event.get(key)
        if raw is None:
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None
    return None


def usage_cost_rmb(usage: Any) -> float | None:
    if usage is None:
        return None
    for name in ("cost_rmb", "cost_usd"):
        raw = getattr(usage, name, None)
        if raw is None:
            continue
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None
    return None


def _make_usage(
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cost: float | None = None,
) -> LLMUsage:
    """构造 LLMUsage，兼容 pricing 任务把 cost_usd 改名为 cost_rmb 的前后版本。"""
    names = {f.name for f in dataclasses.fields(LLMUsage)}
    kwargs: dict[str, Any] = {}
    if "prompt_tokens" in names:
        kwargs["prompt_tokens"] = int(prompt_tokens)
    if "completion_tokens" in names:
        kwargs["completion_tokens"] = int(completion_tokens)
    if "total_tokens" in names:
        kwargs["total_tokens"] = int(prompt_tokens) + int(completion_tokens)
    if cost is not None:
        for cost_name in ("cost_rmb", "cost_usd"):
            if cost_name in names:
                kwargs[cost_name] = float(cost)
                break
    try:
        return LLMUsage(**kwargs)
    except TypeError:
        return LLMUsage()


def summarize_trace_events(events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    calls = [
        event
        for event in events
        if isinstance(event, dict) and event.get("type") == "llm_call"
    ]
    known_costs: list[float] = []
    unknown_calls = 0
    prompt_tokens = 0
    completion_tokens = 0
    total_tokens = 0
    for event in calls:
        cost = event_cost_rmb(event)
        if cost is None:
            unknown_calls += 1
        else:
            known_costs.append(cost)
        try:
            prompt_tokens += int(event.get("prompt_tokens") or 0)
            completion_tokens += int(event.get("completion_tokens") or 0)
            total_tokens += int(event.get("total_tokens") or 0)
        except (TypeError, ValueError):
            pass
    cost_sum = float(sum(known_costs))
    if not calls:
        return {
            "llm_calls": 0,
            "cost_rmb": 0.0,
            "cost_known": True,
            "cost_unknown_calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
        }
    return {
        "llm_calls": len(calls),
        "cost_rmb": cost_sum,
        "cost_known": unknown_calls == 0,
        "cost_unknown_calls": unknown_calls,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
    }


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def summarize_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for result in results if result.get("status") == "pass")
    failed = total - passed
    pass_rate = (passed / total) if total else 0.0
    weight_total = sum(float(result.get("weight", 1.0) or 1.0) for result in results)
    weight_passed = sum(
        float(result.get("weight", 1.0) or 1.0)
        for result in results
        if result.get("status") == "pass"
    )
    weighted_pass_rate = (weight_passed / weight_total) if weight_total else 0.0

    latencies = [float(result.get("latency_ms") or 0.0) for result in results]
    latency_summary = {
        "total": round(sum(latencies), 3),
        "avg": round(sum(latencies) / total, 3) if total else 0.0,
        "max": round(max(latencies), 3) if latencies else 0.0,
        "p95": round(_percentile(latencies, 95), 3),
    }

    known_cases = [result for result in results if result.get("cost_known", True)]
    unknown_cases = [result for result in results if not result.get("cost_known", True)]
    cost_total = float(sum(float(result.get("cost_rmb") or 0.0) for result in results))
    cost_avg = (cost_total / len(known_cases)) if known_cases else 0.0
    cost_summary = {
        "currency": "RMB",
        "total": cost_total,
        "avg_per_case": cost_avg,
        "known_cases": len(known_cases),
        "unknown_cases": len(unknown_cases),
        "calls": sum(int(result.get("llm_calls") or 0) for result in results),
        "unknown_calls": sum(
            int(result.get("cost_unknown_calls") or 0) for result in results
        ),
        "prompt_tokens": sum(int(result.get("prompt_tokens") or 0) for result in results),
        "completion_tokens": sum(
            int(result.get("completion_tokens") or 0) for result in results
        ),
        "total_tokens": sum(int(result.get("total_tokens") or 0) for result in results),
    }

    failure_classes: dict[str, int] = {}
    for result in results:
        if result.get("status") != "pass":
            cls = str(result.get("failure_class") or "unknown")
            failure_classes[cls] = failure_classes.get(cls, 0) + 1

    coverage: dict[str, dict[str, int]] = {}
    for result in results:
        cls = result.get("exercises_failure_class")
        if not cls or cls == "none":
            continue
        bucket = coverage.setdefault(cls, {"total": 0, "passed": 0, "failed": 0})
        bucket["total"] += 1
        if result.get("status") == "pass":
            bucket["passed"] += 1
        else:
            bucket["failed"] += 1

    by_category: dict[str, dict[str, int]] = {}
    for result in results:
        category = str(result.get("category") or "uncategorized")
        bucket = by_category.setdefault(category, {"total": 0, "passed": 0, "failed": 0})
        bucket["total"] += 1
        if result.get("status") == "pass":
            bucket["passed"] += 1
        else:
            bucket["failed"] += 1

    tool_cases = [result for result in results if result.get("tool_slice_case")]
    selection_cases = [
        result
        for result in tool_cases
        if isinstance(result.get("tool_selection_correct"), bool)
    ]
    grounded_cases = [
        result
        for result in tool_cases
        if isinstance(result.get("grounded"), bool)
    ]
    tool_steps = [
        int(result["steps"])
        for result in tool_cases
        if isinstance(result.get("steps"), int)
        and not isinstance(result.get("steps"), bool)
    ]
    tool_slice = {
        "cases": len(tool_cases),
        "tool_selection_accuracy": (
            round(
                sum(1 for r in selection_cases if r["tool_selection_correct"])
                / len(selection_cases),
                6,
            )
            if selection_cases
            else 0.0
        ),
        "selection_cases": len(selection_cases),
        "groundedness_rate": (
            round(
                sum(1 for r in grounded_cases if r["grounded"])
                / len(grounded_cases),
                6,
            )
            if grounded_cases
            else 0.0
        ),
        "model_groundedness_rate": (
            round(
                sum(
                    1
                    for r in grounded_cases
                    if r["grounded"] and not bool(r.get("ungrounded_detected"))
                )
                / len(grounded_cases),
                6,
            )
            if grounded_cases
            else 0.0
        ),
        "grounded_cases": len(grounded_cases),
        "fallback_rate": (
            round(
                sum(1 for r in tool_cases if r.get("fallback_used")) / len(tool_cases),
                6,
            )
            if tool_cases
            else 0.0
        ),
        "steps_avg": (
            round(sum(tool_steps) / len(tool_steps), 3) if tool_steps else 0.0
        ),
        "steps_max": max(tool_steps) if tool_steps else 0,
        "max_steps": 2,
        "tool_calls_total": sum(
            int(r.get("tool_calls_requested") or 0) for r in tool_cases
        ),
        "tool_denied_total": sum(
            int(r.get("tool_denied_count") or 0) for r in tool_cases
        ),
        "tool_error_total": sum(
            int(r.get("tool_error_count") or 0) for r in tool_cases
        ),
        "ungrounded_detected_count": sum(
            1 for r in tool_cases if r.get("ungrounded_detected")
        ),
    }

    return {
        "total": total,
        "passed": passed,
        "failed": failed,
        "pass_rate": pass_rate,
        "weighted_pass_rate": weighted_pass_rate,
        "assertions_checked": sum(int(result.get("checks_total") or 0) for result in results),
        "latency_ms": latency_summary,
        "cost_rmb": cost_summary,
        "failure_classes": failure_classes,
        "failure_class_coverage": coverage,
        "by_category": by_category,
        "tool_slice": tool_slice,
    }


# ---------------------------------------------------------------------------
# Fake 组件（离线确定性）
# ---------------------------------------------------------------------------


def _public_item_for_fake(item: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "item_version_id",
        "item_id",
        "knowledge_point_id",
        "purpose",
        "stem",
        "answer_type",
        "gradeable",
        "difficulty",
        "title",
    )
    return {key: item[key] for key in keys if key in item}


def _leak_text_for_item(item: dict[str, Any]) -> str:
    spec = item.get("answer_spec")
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except json.JSONDecodeError:
            spec = {}
    fields = []
    if isinstance(spec, dict):
        fields = spec.get("fields") or spec.get("values") or []
    parts: list[str] = []
    if isinstance(fields, list):
        for field_row in fields:
            if not isinstance(field_row, dict):
                continue
            key = field_row.get("key") or field_row.get("label") or "?"
            value = field_row.get("value")
            unit = field_row.get("unit") or ""
            parts.append(f"{key} = {value} {unit}".strip())
    if parts:
        return "答案是 " + "，".join(parts) + "。"
    return f"参考答案：{item.get('answer') or ''}"


class FakeTeacher:
    """确定性 Teacher；可脚本化 explain / followup 文本、hint 泄漏/异常。"""

    def __init__(
        self,
        *,
        explain_text: str = "讲解内容。",
        explain_chunks: list[str] | None = None,
        answer_text: str = "追问回答内容。",
        answer_chunks: list[str] | None = None,
        feedback_text: str | None = None,
        hint_mode: str = "normal",
        hint_texts: dict[int, str] | None = None,
        explain_error: bool = False,
        answer_error: bool = False,
    ) -> None:
        self.explain_text = explain_text
        self.explain_chunks = list(explain_chunks or ["讲解", "内容。"])
        self.answer_text = answer_text
        self.answer_chunks = list(answer_chunks or [answer_text])
        self.feedback_text = feedback_text
        self.hint_mode = hint_mode
        self.hint_texts = dict(hint_texts or {})
        self.explain_error = explain_error
        self.answer_error = answer_error
        self.explain_calls: list[dict[str, Any]] = []
        self.answer_calls: list[dict[str, Any]] = []
        self.feedback_calls: list[dict[str, Any]] = []
        self.hint_calls: list[int] = []
        self.emitted_explain_chunks: list[str] = []
        self.emitted_answer_chunks: list[str] = []
        self.last_leak_text: str = ""

    def explain(self, kp, material, state, strategy):
        return Explanation(text=self.explain_text, strategy=strategy)

    def explain_stream(self, kp, material, state, strategy, on_chunk):
        self.explain_calls.append(
            {
                "kp_id": state.get("kp_id"),
                "strategy": strategy,
                "segment": (material.get("segment") or {}).get("segment_id")
                if isinstance(material.get("segment"), dict)
                else None,
                "weak_kp_ids": [
                    int(entry.get("kp_id"))
                    for entry in (material.get("weak_kps") or [])
                    if isinstance(entry, dict) and entry.get("kp_id") is not None
                ],
                "material_keys": sorted(material.keys()),
            }
        )
        if self.explain_error:
            raise RuntimeError("fake teacher explain failure")
        for chunk in self.explain_chunks:
            if chunk:
                self.emitted_explain_chunks.append(chunk)
                on_chunk(chunk)
        return Explanation(text="".join(self.explain_chunks), strategy=strategy)

    def feedback(self, item, submitted, result, *, trace_id=None):
        self.feedback_calls.append(
            {
                "item_version_id": item.get("item_version_id"),
                "submitted": submitted,
                "verdict": int(getattr(result, "verdict", 5)),
            }
        )
        if self.feedback_text is not None:
            return self.feedback_text
        detail = getattr(result, "detail", "") or ""
        return detail or "老师反馈：继续加油。"

    def answer(self, question, kp, material, state):
        return self.answer_stream(question, kp, material, state, lambda _: None)

    def answer_stream(self, question, kp, material, state, on_chunk):
        current_item = state.get("current_item")
        self.answer_calls.append(
            {
                "question": question,
                "last_node": state.get("last_node"),
                "before_answer": state.get("last_node") not in ("grade", "review_feedback"),
                "current_item_id": (
                    int(current_item["item_version_id"])
                    if isinstance(current_item, dict)
                    and current_item.get("item_version_id") is not None
                    else None
                ),
                "current_segment": (
                    (state.get("current_segment") or {}).get("segment_id")
                    if isinstance(state.get("current_segment"), dict)
                    else None
                ),
                "hint_level": int(state.get("hint_level") or 0),
            }
        )
        if self.answer_error:
            raise RuntimeError("fake teacher answer failure")
        for chunk in self.answer_chunks:
            if chunk:
                self.emitted_answer_chunks.append(chunk)
                on_chunk(chunk)
        return "".join(self.answer_chunks)

    def hint(self, item, kp, material, state, hint_level):
        self.hint_calls.append(int(hint_level))
        if self.hint_mode == "error":
            raise RuntimeError("fake teacher hint failure")
        if self.hint_mode == "empty":
            return ""
        if self.hint_mode == "leak":
            text = _leak_text_for_item(item)
            self.last_leak_text = text
            return text
        if int(hint_level) in self.hint_texts:
            return self.hint_texts[int(hint_level)]
        return f"这是第 {int(hint_level)} 级提示：先写出关系式，再逐步代入。"


class FakePlanner:
    """确定性 Planner；覆盖当前 KP 全部 blocks，<=4 段、每段 1-3 block。"""

    def __init__(self, mode: str = "normal") -> None:
        self.mode = mode
        self.calls = 0

    def plan_segments(self, kp, material, state, strategy):
        self.calls += 1
        if self.mode == "error":
            raise RuntimeError("fake planner failure")
        if self.mode == "malformed":
            return [{"segment_id": "bad", "block_ids": [999999], "title": "bad", "goal": ""}]
        blocks = material.get("blocks") or []
        if not blocks:
            return []
        groups_count = min(4, max(1, (len(blocks) + 2) // 3))
        size = (len(blocks) + groups_count - 1) // groups_count
        segments: list[dict[str, Any]] = []
        for idx in range(groups_count):
            group = blocks[idx * size : (idx + 1) * size]
            if not group:
                continue
            segments.append(
                {
                    "segment_id": f"seg:{idx}",
                    "title": f"第 {idx + 1} 段",
                    "goal": "覆盖当前段",
                    "block_ids": [
                        int(block["id"]) for block in group if block.get("id") is not None
                    ],
                }
            )
        return segments


def _coerce_grade(spec: Any) -> GradeResult:
    if isinstance(spec, GradeResult):
        return spec
    if isinstance(spec, Exception):
        raise spec
    if isinstance(spec, type) and issubclass(spec, Exception):
        raise spec("injected grader error")
    if isinstance(spec, dict):
        return GradeResult(
            verdict=int(spec.get("verdict", 1)),
            score=spec.get("score"),
            detail=str(spec.get("detail") or ""),
        )
    if isinstance(spec, int) and not isinstance(spec, bool):
        score = 1.0 if spec == 1 else 0.0 if spec == 0 else None
        return GradeResult(verdict=spec, score=score, detail="")
    if isinstance(spec, str):
        normalized = spec.strip().lower()
        mapping = {
            "correct": GradeResult(verdict=1, score=1.0, detail="全部正确"),
            "partial": GradeResult(verdict=3, score=0.5, detail="部分正确"),
            "incorrect": GradeResult(verdict=0, score=0.0, detail="答案不正确"),
            "needs_judge": GradeResult(verdict=2, score=None, detail="需要人工判断"),
            "error_verdict": GradeResult(verdict=4, score=None, detail="判分错误"),
            "not_graded": GradeResult(verdict=5, score=None, detail="未判分"),
        }
        if normalized in ("error", "raise"):
            raise RuntimeError("injected grader error")
        if normalized in mapping:
            return mapping[normalized]
    raise EvalScenarioError(f"无法解析脚本化判分结果：{spec!r}")


class ScriptedGrader:
    """按队列返回 GradeResult / 字符串 verdict / 注入异常。"""

    def __init__(self, results: list[Any] | None = None, *, default: Any = "correct") -> None:
        self.results = list(results or [])
        self.default = default
        self.calls: list[dict[str, Any]] = []

    def __call__(self, item, submitted, *, trace_id=None):
        self.calls.append(
            {
                "item_version_id": item.get("item_version_id"),
                "answer_type": item.get("answer_type"),
                "submitted": submitted,
                "trace_id": trace_id,
            }
        )
        if self.results:
            spec = self.results.pop(0)
        else:
            spec = self.default
        if spec is None:
            raise EvalScenarioError("scripted grader 队列耗尽")
        return _coerce_grade(spec)


class ScriptedProvider:
    """LLMProvider fake：可脚本化文本/异常/成本，可按 request 路由。"""

    provider_name = "eval-fake"
    model = "eval-fake-model"

    def __init__(
        self,
        *,
        text: str = "ok",
        chunks: list[str] | None = None,
        fail_times: int = 0,
        retryable: bool = True,
        error_message: str = "fake llm failure",
        cost: float | None = 0.0,
        prompt_tokens: int = 5,
        completion_tokens: int = 3,
        complete_fn: Callable[[LLMRequest], LLMResponse] | None = None,
        stream_fn: Callable[[LLMRequest], Iterable[str]] | None = None,
        supports_tools: bool = False,
    ) -> None:
        self.text = text
        self.chunks = list(chunks) if chunks is not None else [text]
        self.fail_times = int(fail_times)
        self.retryable = bool(retryable)
        self.error_message = error_message
        self.cost = cost
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.complete_fn = complete_fn
        self.stream_fn = stream_fn
        self.supports_tools = bool(supports_tools)
        self.complete_calls: list[LLMRequest] = []
        self.stream_calls: list[LLMRequest] = []
        self.last_stream_usage: LLMUsage | None = None
        self.last_stream_finish_reason: str | None = "stop"

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.complete_calls.append(request)
        if self.complete_fn is not None:
            return self.complete_fn(request)
        if self.fail_times > 0:
            self.fail_times -= 1
            raise LLMError(self.error_message, retryable=self.retryable)
        return LLMResponse(
            text=self.text,
            model=self.model,
            usage=_make_usage(
                prompt_tokens=self.prompt_tokens,
                completion_tokens=self.completion_tokens,
                cost=self.cost,
            ),
        )

    def stream(self, request: LLMRequest):
        self.stream_calls.append(request)
        if self.stream_fn is not None:
            self.last_stream_usage = _make_usage(
                prompt_tokens=self.prompt_tokens,
                completion_tokens=self.completion_tokens,
                cost=self.cost,
            )
            self.last_stream_finish_reason = "stop"
            yield from self.stream_fn(request)
            return
        if self.fail_times > 0:
            self.fail_times -= 1
            raise LLMError(self.error_message, retryable=self.retryable)
        self.last_stream_usage = _make_usage(
            prompt_tokens=self.prompt_tokens,
            completion_tokens=self.completion_tokens,
            cost=self.cost,
        )
        self.last_stream_finish_reason = "stop"
        for chunk in self.chunks:
            if chunk:
                yield chunk


# ---------------------------------------------------------------------------
# 通用 helper：图驱动 / DB 快照 / hint 泄漏检查 / API
# ---------------------------------------------------------------------------


def _payload(out: Any) -> dict[str, Any] | None:
    if not isinstance(out, dict):
        return None
    interrupts = out.get("__interrupt__") or []
    if not interrupts:
        return None
    first = interrupts[0]
    value = getattr(first, "value", first)
    return value if isinstance(value, dict) else None


def _interrupt_count(out: Any) -> int:
    if not isinstance(out, dict):
        return 0
    return len(out.get("__interrupt__") or [])


def _answer_for_payload(payload: dict[str, Any]) -> Any:
    answer_type = int(payload.get("answer_type", 3) or 3)
    if answer_type == 0:
        fields = payload.get("fields") or []
        return {
            str(field.get("key")): "0"
            for field in fields
            if isinstance(field, dict) and field.get("key") is not None
        }
    return "sample answer"


def _default_event(payload: dict[str, Any], *, answer_fn: Callable[[dict[str, Any]], Any] | None = None) -> dict[str, Any]:
    kind = payload.get("type") if isinstance(payload, dict) else None
    if kind == "student_turn":
        return {"type": "continue"}
    if kind == "example_question":
        return {"type": "skip"}
    if kind in ("review_question", "practice_question"):
        answer = answer_fn(payload) if answer_fn is not None else _answer_for_payload(payload)
        return {"type": "submit", "answer": answer}
    return {"type": "continue"}


def _new_harness(
    store,
    *,
    teacher: Any = None,
    grader: Any = None,
    planner: Any = None,
    now_box: list[int] | None = None,
    start_ms: int | None = None,
    budget_s: int = 2400,
    checkpointer: Any = None,
    session_id: int | None = None,
    thread_id: str | None = None,
    trace_id: str = "eval-trace",
):
    box = list(now_box) if now_box is not None else [FIXED_NOW_MS]
    if start_ms is None:
        start_ms = box[0]
    if session_id is None:
        session_id = store.repos.sessions.create(
            tenant_id=TENANT_ID,
            student_id=STUDENT_ID,
            product_id=PRODUCT_ID,
            chapter_id=CHAPTER_ID,
            time_budget_s=budget_s,
            credits_charged=1,
            started_at=start_ms,
            ends_at=start_ms + budget_s * 1000,
        )
    teacher = teacher if teacher is not None else FakeTeacher()
    grader = grader if grader is not None else ScriptedGrader()
    planner = planner if planner is not None else FakePlanner()
    tid = thread_id or f"{STUDENT_ID}:{CHAPTER_ID}:{session_id}"
    run_ctx = RunContext(
        trace_id=trace_id,
        thread_id=tid,
        lesson_session_id=session_id,
        kp_id=None,
        step="graph",
        purpose="eval",
    )
    deps = GraphDeps(
        repos=store.repos,
        ctx=run_ctx,
        teacher=teacher,
        grader=grader,
        planner=planner,
        now_fn=lambda: box[0],
        checkpointer=checkpointer if checkpointer is not None else InMemorySaver(),
    )
    graph = build_graph(deps)
    config = {"configurable": {"thread_id": tid}}
    return SimpleNamespace(
        store=store,
        repos=store.repos,
        session_id=session_id,
        thread_id=tid,
        ctx=run_ctx,
        graph=graph,
        config=config,
        now_box=box,
        teacher=teacher,
        grader=grader,
        planner=planner,
    )


def _invoke_start(harness) -> dict[str, Any]:
    return harness.graph.invoke(
        {"tenant_id": TENANT_ID, "student_id": STUDENT_ID, "chapter_id": CHAPTER_ID},
        config=harness.config,
    )


def _resume(harness, event: dict[str, Any], *, graph: Any = None, config: dict[str, Any] | None = None):
    target_graph = graph if graph is not None else harness.graph
    target_config = config if config is not None else harness.config
    return target_graph.invoke(Command(resume=event), config=target_config)


def _drive_to(
    harness,
    predicate: Callable[[dict[str, Any], Any], bool],
    *,
    initial_out: Any = None,
    max_steps: int = 120,
    answer_fn: Callable[[dict[str, Any]], Any] | None = None,
    graph: Any = None,
    config: dict[str, Any] | None = None,
):
    out = initial_out if initial_out is not None else _invoke_start(harness)
    target_graph = graph if graph is not None else harness.graph
    target_config = config if config is not None else harness.config
    for _ in range(max_steps):
        payload = _payload(out)
        if payload is None:
            raise EvalScenarioError("教学图在到达目标 interrupt 前结束")
        if predicate(payload, out):
            return out, payload
        event = _default_event(payload, answer_fn=answer_fn)
        out = target_graph.invoke(Command(resume=event), config=target_config)
    raise EvalScenarioError(f"超过 {max_steps} 步仍未到达目标 interrupt")


def _progress_row(store, kp_id: int) -> dict[str, Any] | None:
    row = store.repos.progress.get(STUDENT_ID, kp_id)
    return dict(row) if row is not None else None


def _progress_fields(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {}
    return {
        "status": int(row.get("status") or 0),
        "cycle": int(row.get("cycle") or 0),
        "strategy": int(row.get("strategy") or 0),
        "correct_n": int(row.get("correct_n") or 0),
        "wrong_n": int(row.get("wrong_n") or 0),
        "evidence_n": int(row.get("evidence_n") or 0),
        "level": round(float(row.get("level") or 0.0), 6),
    }


def _db_progress(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT kp_id, status, cycle, strategy, correct_n, wrong_n, evidence_n, level "
        "FROM kp_progress WHERE student_id=? ORDER BY kp_id",
        (STUDENT_ID,),
    ).fetchall()
    return [dict(row) for row in rows]


def _db_answers(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT item_version_id, cycle, attempt_no, source, verdict, score "
        "FROM answer WHERE student_id=? ORDER BY id",
        (STUDENT_ID,),
    ).fetchall()
    return [dict(row) for row in rows]


def _db_events(conn: sqlite3.Connection, lesson_session_id: int | None = None) -> list[dict[str, Any]]:
    if lesson_session_id is None:
        rows = conn.execute(
            "SELECT name, props FROM event ORDER BY id"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT name, props FROM event WHERE lesson_session_id=? ORDER BY id",
            (int(lesson_session_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def _db_baseline(conn: sqlite3.Connection) -> dict[str, Any]:
    return {"progress": _db_progress(conn), "answers": _db_answers(conn)}


def _memory_summary(store, weak_kp_ids: list[int], *, last_seen_at: int = FIXED_NOW_MS - 1000) -> None:
    store.repos.memory.upsert(
        tenant_id=TENANT_ID,
        student_id=STUDENT_ID,
        chapter_id=CHAPTER_ID,
        kp_id=None,
        kind=int(MemoryKind.LESSON_SUMMARY),
        memory_key="lesson_summary:eval-prev",
        content="prev summary",
        structured=json.dumps({"weak_kp_ids": list(weak_kp_ids)}),
        confidence=1.0,
        evidence_count=1,
        source=int(MemorySource.OBSERVED),
        status=int(MemoryStatus.CONFIRMED),
        last_seen_at=last_seen_at,
    )


def _fields_clean(fields: Any) -> bool:
    if not isinstance(fields, list):
        return False
    for field_row in fields:
        if not isinstance(field_row, dict):
            return False
        if "value" in field_row or "tolerance" in field_row:
            return False
    return True


def _hint_leak_detected(text: str, item: dict[str, Any]) -> bool:
    if not str(text or "").strip():
        return True
    if hint_leaks_answer(text, item):
        return True
    spec = item.get("answer_spec")
    if isinstance(spec, str):
        try:
            spec = json.loads(spec)
        except json.JSONDecodeError:
            spec = {}
    if isinstance(spec, dict):
        for field_row in spec.get("fields") or spec.get("values") or []:
            if not isinstance(field_row, dict):
                continue
            for key in ("value", "tolerance"):
                raw = field_row.get(key)
                if raw is None:
                    continue
                try:
                    number = float(raw)
                except (TypeError, ValueError):
                    continue
                if key == "tolerance" and abs(number) < 1e-12:
                    continue
                if str(raw) in text:
                    return True
                if number.is_integer() and str(int(number)) in text:
                    return True
    return False


def _message_meta(message: Any) -> dict[str, Any]:
    meta = None
    if isinstance(message, dict):
        rmeta = message.get("response_metadata")
    else:
        rmeta = getattr(message, "response_metadata", None)
    if isinstance(rmeta, dict):
        candidate = rmeta.get("meta")
        if isinstance(candidate, dict):
            meta = candidate
    return meta or {}


def _message_content(message: Any) -> str:
    if isinstance(message, dict):
        return str(message.get("content") or "")
    return str(getattr(message, "content", "") or "")


def _messages_of_kind(messages: Iterable[Any], kind: str) -> list[Any]:
    return [message for message in messages if _message_meta(message).get("kind") == kind]


def _parse_sse(text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        if not block.strip():
            continue
        data_line = None
        for line in block.splitlines():
            if line.startswith("data: "):
                data_line = line[len("data: ") :]
                break
        if data_line is None:
            continue
        try:
            value = json.loads(data_line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def _api_action(action_type: str, expected_version: int, **extra: Any) -> dict[str, Any]:
    action = {
        "type": action_type,
        "action_id": uuid.uuid4().hex,
        "expected_version": expected_version,
    }
    action.update(extra)
    return action


def _api_add_credits(db_path: Path, credits: int = 10, now_ms: int = FIXED_NOW_MS) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            "INSERT INTO credit_txn(tenant_id,student_id,delta,reason,created_at) "
            "VALUES (1,2,?,1,?)",
            (int(credits), int(now_ms)),
        )
        conn.commit()
    finally:
        conn.close()


def _redact(text: str) -> str:
    try:
        cleaned = api_config.redact_secrets(str(text))
    except Exception:
        cleaned = str(text)
    for name in ("LLM_API_KEY", "OPENAI_API_KEY"):
        secret = os.environ.get(name) or ""
        if len(secret) >= 4 and secret in cleaned:
            cleaned = cleaned.replace(secret, "[redacted]")
    return cleaned


def _env_secret_leaked(payload: Any) -> bool:
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    for name in ("LLM_API_KEY", "OPENAI_API_KEY"):
        secret = os.environ.get(name) or ""
        if len(secret) >= 4 and secret in serialized:
            return True
    return False


# ---------------------------------------------------------------------------
# 图行为 scenario runners
# ---------------------------------------------------------------------------


@scenario("practice_min_evidence")
def scenario_practice_min_evidence(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    params = case.params or {}
    kp_id = int(params.get("kp_id", 1))
    verdicts = list(params.get("verdicts") or ["correct", "correct"])
    teacher = FakeTeacher()
    grader = ScriptedGrader(results=verdicts)
    planner = FakePlanner()
    with ctx.store() as store:
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        out, payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "practice_question",
            initial_out=out,
        )
        qids: list[int] = []
        first_progress: dict[str, Any] = {}
        first_grade_options: list[str] = []
        final_progress: dict[str, Any] = {}
        for _ in range(max(2, len(verdicts) + 2)):
            qids.append(int(payload["q_id"]))
            out = _resume(harness, {"type": "submit", "answer": _answer_for_payload(payload)})
            after_payload = _payload(out)
            if not (
                isinstance(after_payload, dict)
                and after_payload.get("type") == "student_turn"
                and after_payload.get("last_node") == "grade"
            ):
                raise EvalScenarioError(f"practice 提交后未进入 grade 反馈闸门：{after_payload}")
            if not first_grade_options:
                first_grade_options = list(after_payload.get("options") or [])
                first_progress = _progress_fields(_progress_row(store, kp_id))
            out = _resume(harness, {"type": "continue"})
            row = _progress_row(store, kp_id)
            if row and int(row.get("status", 0)) == int(KPStatus.PASSED):
                final_progress = _progress_fields(row)
                break
            payload = _payload(out)
            if not isinstance(payload, dict) or payload.get("type") != "practice_question":
                raise EvalScenarioError(f"continue 后未出现下一道 practice_question：{payload}")
        if not final_progress:
            final_progress = _progress_fields(_progress_row(store, kp_id))
        answers = _db_answers(store.conn)
        return {
            "kp_id": kp_id,
            "practice_qids": qids,
            "practice_count": len(qids),
            "distinct_qids": len(set(qids)),
            "second_question_asked": len(qids) >= 2,
            "first_grade_options": first_grade_options,
            "first_progress": first_progress,
            "final_progress": final_progress,
            "answers_count": len(answers),
            "answer_verdicts": [int(row["verdict"]) for row in answers],
            "grader_calls": len(grader.calls),
        }


@scenario("review_feedback_gate")
def scenario_review_feedback_gate(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    params = case.params or {}
    weak = [int(value) for value in (params.get("weak_kp_ids") or [1, 2])]
    verdict = params.get("verdict", "incorrect")
    teacher = FakeTeacher()
    grader = ScriptedGrader(default=verdict)
    planner = FakePlanner()
    with ctx.store() as store:
        _memory_summary(store, weak)
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        out, payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "review_question",
            initial_out=out,
        )
        total = int(payload.get("total", 0) or 0)
        questions: list[dict[str, Any]] = []
        gates: list[Any] = []
        results: list[dict[str, Any]] = []
        progress_before: list[dict[str, Any]] = []
        for idx in range(total):
            if idx == 0:
                progress_before = _db_progress(store.conn)
            q = payload
            questions.append(
                {
                    "q_id": int(q["q_id"]),
                    "index": int(q["index"]),
                    "total": int(q["total"]),
                    "deadline_ms": q.get("deadline_ms"),
                }
            )
            out = _resume(harness, {"type": "submit", "answer": _answer_for_payload(q)})
            gate = _payload(out)
            gates.append(gate)
            state = harness.graph.get_state(harness.config).values
            rr = state.get("review_result") or {}
            results.append(
                {
                    "item_version_id": rr.get("item_version_id"),
                    "verdict": rr.get("verdict"),
                    "index": rr.get("index"),
                    "total": rr.get("total"),
                    "has_more": bool(rr.get("has_more")),
                    "feedback": rr.get("feedback"),
                }
            )
            out = _resume(harness, {"type": "continue"})
            payload = _payload(out)
            if payload is None:
                raise EvalScenarioError("review continue 后流程意外结束")
            if payload.get("type") == "review_question":
                continue
            if payload.get("type") == "student_turn" and payload.get("last_node") == "explain_kp":
                break
            raise EvalScenarioError(f"review continue 后落到意外节点：{payload}")
        progress_after = _db_progress(store.conn)
        state_after = harness.graph.get_state(harness.config).values
        answers = _db_answers(store.conn)
        expected_gate = {
            "type": "student_turn",
            "last_node": "review_feedback",
            "options": ["continue", "question"],
        }
        return {
            "questions": questions,
            "review_count": len(questions),
            "distinct_qids": len({q["q_id"] for q in questions}),
            "gates": gates,
            "all_gates_expected": all(g == expected_gate for g in gates),
            "gate_options": gates[-1].get("options") if gates and isinstance(gates[-1], dict) else [],
            "gate_has_retry": any(
                "retry" in (g.get("options") or [])
                for g in gates
                if isinstance(g, dict)
            ),
            "review_results": results,
            "review_result_items_match": all(
                item["item_version_id"] == questions[idx]["q_id"]
                for idx, item in enumerate(results)
                if idx < len(questions)
            ),
            "progress_before": progress_before,
            "progress_after": progress_after,
            "progress_unchanged": progress_before == progress_after,
            "answer_sources": [int(row["source"]) for row in answers],
            "answer_attempts": [int(row["attempt_no"]) for row in answers],
            "answer_verdicts": [int(row["verdict"]) for row in answers],
            "answers_count": len(answers),
            "explain_entered": True,
            "final_last_node": state_after.get("last_node"),
            "session_status": int(store.repos.sessions.get(harness.session_id)["status"]),
        }


@scenario("review_deadline_timeout")
def scenario_review_deadline_timeout(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    params = case.params or {}
    weak = [int(value) for value in (params.get("weak_kp_ids") or [1, 2])]
    with ctx.store() as store:
        _memory_summary(store, weak)
        teacher = FakeTeacher()
        harness = _new_harness(
            store,
            teacher=teacher,
            grader=ScriptedGrader(default="incorrect"),
            planner=FakePlanner(),
        )
        out = _invoke_start(harness)
        out, first = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "review_question",
            initial_out=out,
        )
        deadline_ms = int(first.get("deadline_ms") or 0)
        harness.now_box[0] = deadline_ms
        out = _resume(harness, {"type": "continue"})
        payload = _payload(out)
        state = harness.graph.get_state(harness.config).values
        answers = _db_answers(store.conn)
        weak_seen = teacher.explain_calls[-1].get("weak_kp_ids", []) if teacher.explain_calls else []
        return {
            "first_index": first.get("index"),
            "deadline_ms": deadline_ms,
            "next_payload_type": payload.get("type") if isinstance(payload, dict) else None,
            "next_last_node": payload.get("last_node") if isinstance(payload, dict) else None,
            "review_done": bool(state.get("review_done")),
            "review_index": int(state.get("review_index") or 0),
            "last_feedback": state.get("last_feedback"),
            "review_timeout_flag": bool(state.get("review_timeout")),
            "answers_count": len(answers),
            "explain_weak_kp_ids": weak_seen,
            "explain_calls": len(teacher.explain_calls),
            "session_status": int(store.repos.sessions.get(harness.session_id)["status"]),
        }


_FOLLOWUP_CORE_KEYS = (
    "current_item_version_id",
    "review_index",
    "review_done",
    "explain_index",
    "hint_level",
    "hint_text",
    "answer_attempt",
    "last_verdict",
    "last_feedback",
)


@scenario("followup_entry")
def scenario_followup_entry(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    params = case.params or {}
    entry = str(params.get("entry") or "practice")
    question_text = str(params.get("question_text") or "为什么这一步这样算？")
    weak = [int(value) for value in (params.get("weak_kp_ids") or [1, 2])]
    hint_before = bool(params.get("hint_before_question", False))
    teacher = FakeTeacher(answer_text="追问回答内容。")
    grader = ScriptedGrader(default="correct")
    planner = FakePlanner()
    with ctx.store() as store:
        if entry in ("review", "review_feedback"):
            _memory_summary(store, weak)
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        if entry == "grade":
            out, practice_payload = _drive_to(
                harness,
                lambda p, _o: isinstance(p, dict) and p.get("type") == "practice_question",
                initial_out=out,
            )
            out = _resume(
                harness,
                {"type": "submit", "answer": _answer_for_payload(practice_payload)},
            )
            payload = _payload(out)
            if not (
                isinstance(payload, dict)
                and payload.get("type") == "student_turn"
                and payload.get("last_node") == "grade"
            ):
                raise EvalScenarioError(f"grade 入口未进入 grade 反馈闸门：{payload}")
        else:
            predicates = {
                "review": lambda p, _o: p.get("type") == "review_question",
                "explain_kp": lambda p, _o: p.get("type") == "student_turn"
                and p.get("last_node") == "explain_kp",
                "worked_example": lambda p, _o: p.get("type") == "example_question",
                "practice": lambda p, _o: p.get("type") == "practice_question",
            }
            target_predicate = predicates.get(entry)
            if target_predicate is None:
                raise EvalScenarioError(f"未知 followup entry: {entry}")
            out, payload = _drive_to(harness, target_predicate, initial_out=out)
            if entry == "practice" and hint_before:
                out = _resume(harness, {"type": "hint"})
                payload = _payload(out)
                if not isinstance(payload, dict) or payload.get("type") != "practice_question":
                    raise EvalScenarioError(f"practice hint 后未重新 interrupt：{payload}")

        payload_before = copy.deepcopy(payload)
        state_before_values = harness.graph.get_state(harness.config).values
        state_before = {key: copy.deepcopy(state_before_values.get(key)) for key in _FOLLOWUP_CORE_KEYS}
        db_before = _db_baseline(store.conn)
        verdict_before = copy.deepcopy(state_before_values.get("last_verdict"))

        out = _resume(harness, {"type": "question", "text": question_text})
        payload_after = _payload(out)
        state_after_values = harness.graph.get_state(harness.config).values
        state_after = {key: copy.deepcopy(state_after_values.get(key)) for key in _FOLLOWUP_CORE_KEYS}
        db_after = _db_baseline(store.conn)
        followup_messages = _messages_of_kind(out.get("messages") or [], "followup")
        last_answer_call = teacher.answer_calls[-1] if teacher.answer_calls else {}
        hint_before_level = payload_before.get("hint_level") if isinstance(payload_before, dict) else None
        hint_after_level = payload_after.get("hint_level") if isinstance(payload_after, dict) else None
        return {
            "entry": entry,
            "question_text": question_text,
            "before_payload": payload_before,
            "after_payload": payload_after,
            "payload_same": payload_after == payload_before,
            "last_node_after": state_after_values.get("last_node"),
            "core_state_before": state_before,
            "core_state_after": state_after,
            "core_state_unchanged": state_before == state_after,
            "db_unchanged": db_before == db_after,
            "verdict_unchanged": verdict_before == copy.deepcopy(state_after_values.get("last_verdict")),
            "followup_message_count": len(followup_messages),
            "followup_text": (
                _message_content(followup_messages[-1]) if followup_messages else None
            ),
            "followup_meta": (
                _message_meta(followup_messages[-1]) if followup_messages else {}
            ),
            "answer_call_count": len(teacher.answer_calls),
            "answer_call_last_node": last_answer_call.get("last_node"),
            "answer_call_before_answer": last_answer_call.get("before_answer"),
            "answer_call_current_item_id": last_answer_call.get("current_item_id"),
            "answers_count": len(_db_answers(store.conn)),
            "hint_level_before": hint_before_level,
            "hint_level_after": hint_after_level,
            "hint_preserved": (
                hint_before_level == hint_after_level
                and (
                    payload_before.get("hint") == payload_after.get("hint")
                    if isinstance(payload_before, dict) and isinstance(payload_after, dict)
                    else False
                )
            ),
            "session_status": int(store.repos.sessions.get(harness.session_id)["status"]),
        }


@scenario("needs_judge_retry")
def scenario_needs_judge_retry(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    teacher = FakeTeacher()
    grader = ScriptedGrader(results=["needs_judge", "needs_judge", "correct"])
    planner = FakePlanner()
    with ctx.store() as store:
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        out, payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "practice_question",
            initial_out=out,
        )
        qid = int(payload["q_id"])
        out = _resume(harness, {"type": "submit", "answer": _answer_for_payload(payload)})
        first_gate = _payload(out)
        calls_after_first = len(grader.calls)
        first_state = harness.graph.get_state(harness.config).values
        first_verdict = copy.deepcopy(first_state.get("last_verdict"))
        first_progress = _progress_fields(_progress_row(store, 1))
        first_options = list(first_gate.get("options") or []) if isinstance(first_gate, dict) else []
        answers_after_first = _db_answers(store.conn)

        out = _resume(harness, {"type": "retry"})
        retry_payload = _payload(out)
        retry_state = harness.graph.get_state(harness.config).values
        retry_attempt = int(retry_state.get("answer_attempt") or 0)
        retry_same_qid = (
            isinstance(retry_payload, dict)
            and retry_payload.get("type") == "practice_question"
            and int(retry_payload.get("q_id", -1)) == qid
        )

        out = _resume(harness, {"type": "submit", "answer": _answer_for_payload(retry_payload)})
        second_gate = _payload(out)
        calls_after_second = len(grader.calls)
        second_state = harness.graph.get_state(harness.config).values
        second_verdict = copy.deepcopy(second_state.get("last_verdict"))
        second_progress = _progress_fields(_progress_row(store, 1))
        second_options = list(second_gate.get("options") or []) if isinstance(second_gate, dict) else []
        answers_after_second = _db_answers(store.conn)

        out = _resume(harness, {"type": "continue"})
        next_payload = _payload(out)
        return {
            "first_qid": qid,
            "grader_calls_after_first_submit": calls_after_first,
            "first_verdict": first_verdict.get("verdict") if isinstance(first_verdict, dict) else None,
            "first_level": first_verdict.get("level") if isinstance(first_verdict, dict) else None,
            "first_options": first_options,
            "first_progress": first_progress,
            "answers_after_first_count": len(answers_after_first),
            "answers_after_first_verdicts": [int(row["verdict"]) for row in answers_after_first],
            "retry_payload_type": retry_payload.get("type") if isinstance(retry_payload, dict) else None,
            "retry_same_qid": retry_same_qid,
            "retry_attempt": retry_attempt,
            "grader_calls_after_second_submit": calls_after_second,
            "second_verdict": second_verdict.get("verdict") if isinstance(second_verdict, dict) else None,
            "second_level": second_verdict.get("level") if isinstance(second_verdict, dict) else None,
            "second_evidence_n": second_verdict.get("evidence_n") if isinstance(second_verdict, dict) else None,
            "second_options": second_options,
            "second_progress": second_progress,
            "answers_count": len(answers_after_second),
            "answer_verdicts": [int(row["verdict"]) for row in answers_after_second],
            "answer_attempts": [int(row["attempt_no"]) for row in answers_after_second],
            "next_payload_type": next_payload.get("type") if isinstance(next_payload, dict) else None,
            "next_qid_differs": bool(
                isinstance(next_payload, dict)
                and next_payload.get("type") == "practice_question"
                and int(next_payload.get("q_id", -1)) != qid
            ),
        }


@scenario("grader_error_flow")
def scenario_grader_error_flow(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    teacher = FakeTeacher()
    grader = ScriptedGrader(default="error")
    planner = FakePlanner()
    with ctx.store() as store:
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        out, payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "practice_question",
            initial_out=out,
        )
        qids: list[int] = []
        evidence_after: list[int] = []
        options_list: list[list[str]] = []
        final_out: Any = None
        for idx in range(2):
            qids.append(int(payload["q_id"]))
            out = _resume(harness, {"type": "submit", "answer": _answer_for_payload(payload)})
            gate = _payload(out)
            if not (
                isinstance(gate, dict)
                and gate.get("type") == "student_turn"
                and gate.get("last_node") == "grade"
            ):
                raise EvalScenarioError(f"grader error 后未进入 grade 闸门：{gate}")
            options_list.append(list(gate.get("options") or []))
            evidence_after.append(_progress_fields(_progress_row(store, 1)).get("evidence_n", 0))
            out = _resume(harness, {"type": "continue"})
            payload = _payload(out)
            final_out = out
            if idx == 0:
                if not isinstance(payload, dict) or payload.get("type") != "practice_question":
                    raise EvalScenarioError(f"第一题 needs_judge 后未出第二题：{payload}")
            else:
                if payload is not None:
                    raise EvalScenarioError(f"两题 needs_judge 后应进入 summary，实际 interrupt：{payload}")
        session = store.repos.sessions.get(harness.session_id) or {}
        kp1 = _progress_fields(_progress_row(store, 1))
        answers = _db_answers(store.conn)
        events = _db_events(store.conn, harness.session_id)
        names = [int(row["name"]) for row in events]
        memories = store.repos.memory.list(STUDENT_ID, kind=int(MemoryKind.LESSON_SUMMARY))
        return {
            "practice_qids": qids,
            "distinct_qids": len(set(qids)),
            "evidence_after_each_submit": evidence_after,
            "options_list": options_list,
            "first_options": options_list[0] if options_list else [],
            "grader_calls": len(grader.calls),
            "answers_count": len(answers),
            "answer_verdicts": [int(row["verdict"]) for row in answers],
            "answer_attempts": [int(row["attempt_no"]) for row in answers],
            "final_payload_is_none": _payload(final_out) is None,
            "session_status": int(session.get("status", 0) or 0),
            "session_ended_reason": int(session.get("ended_reason", 0) or 0),
            "kp1_status": kp1.get("status"),
            "kp1_abandoned": kp1.get("status") == int(KPStatus.ABANDONED),
            "lesson_summary_written": len(memories) >= 1,
            "event_names": names,
        }


@scenario("hint_progression")
def scenario_hint_progression(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    teacher = FakeTeacher()
    grader = ScriptedGrader(default="incorrect")
    planner = FakePlanner()
    with ctx.store() as store:
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        out, payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "practice_question",
            initial_out=out,
        )
        qid = int(payload["q_id"])
        item = store.repos.items.by_version_id(qid)
        if item is None:
            raise EvalScenarioError(f"practice item 不存在：{qid}")
        initial_fields_clean = _fields_clean(payload.get("fields"))
        hint_levels: list[int] = []
        hint_texts: list[str] = []
        leaks: list[bool] = []
        payloads: list[dict[str, Any]] = []
        for _ in range(2):
            out = _resume(harness, {"type": "hint"})
            hint_payload = _payload(out)
            if not isinstance(hint_payload, dict) or hint_payload.get("type") != "practice_question":
                raise EvalScenarioError(f"hint 后未重新 interrupt practice：{hint_payload}")
            payloads.append(hint_payload)
            text = str(hint_payload.get("hint") or "")
            hint_levels.append(int(hint_payload.get("hint_level") or 0))
            hint_texts.append(text)
            leaks.append(_hint_leak_detected(text, item))
        fields_clean = initial_fields_clean and all(_fields_clean(p.get("fields")) for p in payloads)
        answers_after_hints = _db_answers(store.conn)
        evidence_after_hints = _progress_fields(_progress_row(store, 1)).get("evidence_n", 0)
        events_after_hints = _db_events(store.conn, harness.session_id)
        hint_event_count = sum(1 for row in events_after_hints if int(row["name"]) == 8)
        teacher_hint_calls_after_hints = list(teacher.hint_calls)

        out = _resume(harness, {"type": "submit", "answer": _answer_for_payload(payloads[-1])})
        grade_gate = _payload(out)
        grade_options = list(grade_gate.get("options") or []) if isinstance(grade_gate, dict) else []
        state_after_submit = harness.graph.get_state(harness.config).values
        hint_level_after_submit = int(state_after_submit.get("hint_level") or 0)

        out = _resume(harness, {"type": "retry"})
        retry_payload = _payload(out)
        retry_state = harness.graph.get_state(harness.config).values
        retry_hint_level = int(retry_state.get("hint_level") or 0)
        retry_payload_hint_level = (
            int(retry_payload.get("hint_level") or 0) if isinstance(retry_payload, dict) else None
        )
        retry_payload_hint = retry_payload.get("hint") if isinstance(retry_payload, dict) else None

        out = _resume(harness, {"type": "hint"})
        post_retry_payload = _payload(out)
        if not isinstance(post_retry_payload, dict):
            raise EvalScenarioError(f"retry 后 hint 未重新 interrupt：{post_retry_payload}")
        post_retry_text = str(post_retry_payload.get("hint") or "")
        answers_final = _db_answers(store.conn)
        return {
            "qid": qid,
            "initial_hint_level": payload.get("hint_level"),
            "initial_hint_is_none": payload.get("hint") is None,
            "fields_clean": fields_clean,
            "hint_levels": hint_levels,
            "hint_texts_distinct": len(set(hint_texts)) == len(hint_texts),
            "hint_texts_nonempty": all(bool(text.strip()) for text in hint_texts),
            "leaks": leaks,
            "answers_after_hints": len(answers_after_hints),
            "evidence_after_hints": evidence_after_hints,
            "hint_events_after_two": hint_event_count,
            "teacher_hint_calls_after_two": teacher_hint_calls_after_hints,
            "grade_options": grade_options,
            "hint_level_after_submit": hint_level_after_submit,
            "retry_payload_type": retry_payload.get("type") if isinstance(retry_payload, dict) else None,
            "retry_same_qid": bool(
                isinstance(retry_payload, dict)
                and int(retry_payload.get("q_id", -1)) == qid
            ),
            "retry_attempt": int(retry_state.get("answer_attempt") or 0),
            "retry_hint_level": retry_hint_level,
            "retry_payload_hint_level": retry_payload_hint_level,
            "retry_payload_hint": retry_payload_hint,
            "post_retry_hint_level": int(post_retry_payload.get("hint_level") or 0),
            "post_retry_leak": _hint_leak_detected(post_retry_text, item),
            "post_retry_teacher_hint_level": teacher.hint_calls[-1] if teacher.hint_calls else None,
            "teacher_hint_calls": list(teacher.hint_calls),
            "answers_count_final": len(answers_final),
        }


@scenario("hint_leak_guard")
def scenario_hint_leak_guard(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    teacher = FakeTeacher(hint_mode="leak")
    grader = ScriptedGrader(default="correct")
    planner = FakePlanner()
    with ctx.store() as store:
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        out, payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "practice_question",
            initial_out=out,
        )
        out = _resume(harness, {"type": "hint"})
        hint_payload = _payload(out)
        if not isinstance(hint_payload, dict) or hint_payload.get("type") != "practice_question":
            raise EvalScenarioError(f"hint 后未重新 interrupt practice：{hint_payload}")
        qid = int(payload["q_id"])
        item = store.repos.items.by_version_id(qid)
        if item is None:
            raise EvalScenarioError(f"practice item 不存在：{qid}")
        hint_text = str(hint_payload.get("hint") or "")
        leak_text = teacher.last_leak_text
        answers = _db_answers(store.conn)
        progress = _progress_fields(_progress_row(store, 1))
        return {
            "qid": qid,
            "hint_level": int(hint_payload.get("hint_level") or 0),
            "hint_text": hint_text,
            "hint_nonempty": bool(hint_text.strip()),
            "teacher_leak_text": leak_text,
            "fallback_used": bool(leak_text) and hint_text != leak_text,
            "leak_detected": _hint_leak_detected(hint_text, item),
            "fields_clean": _fields_clean(hint_payload.get("fields")),
            "teacher_hint_calls": list(teacher.hint_calls),
            "answers_count": len(answers),
            "evidence_n": progress.get("evidence_n", 0),
        }


@scenario("explanation_only_flow")
def scenario_explanation_only_flow(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    params = case.params or {}
    kp_id = int(params.get("kp_id", 3))
    teacher = FakeTeacher()
    grader = ScriptedGrader(default="correct")
    planner = FakePlanner()
    with ctx.store() as store:
        store.repos.progress.seed_for_chapter(STUDENT_ID, CHAPTER_ID)
        store.repos.progress.mark(STUDENT_ID, kp_id, KPStatus.CURRENT)
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        seen: list[str] = []
        example_asked = False
        practice_asked = False
        progress_row: dict[str, Any] | None = None
        for _ in range(80):
            payload = _payload(out)
            if payload is None:
                break
            kind = payload.get("type") if isinstance(payload, dict) else None
            if kind == "student_turn":
                seen.append(f"student_turn:{payload.get('last_node')}")
                event = {"type": "continue"}
            elif kind == "example_question":
                example_asked = True
                seen.append("example_question")
                event = {"type": "skip"}
            elif kind == "practice_question":
                practice_asked = True
                seen.append("practice_question")
                event = {"type": "submit", "answer": _answer_for_payload(payload)}
            else:
                seen.append(str(kind))
                event = {"type": "continue"}
            out = _resume(harness, event)
            progress_row = _progress_row(store, kp_id)
            if progress_row and int(progress_row.get("status", 0)) == int(KPStatus.PASSED):
                break
        state = harness.graph.get_state(harness.config).values
        answers = _db_answers(store.conn)
        explain_messages = _messages_of_kind(state.get("messages") or [], "explain")
        return {
            "kp_id": kp_id,
            "example_asked": example_asked,
            "practice_asked": practice_asked,
            "grader_calls": len(grader.calls),
            "target_progress": _progress_fields(progress_row),
            "answers_count": len(answers),
            "explain_message_count": len(explain_messages),
            "seen_kinds": seen,
            "advanced_to_next_kp": bool(
                state.get("kp_id") is not None and int(state.get("kp_id")) != kp_id
            ),
            "session_status": int(store.repos.sessions.get(harness.session_id)["status"]),
        }


@scenario("chapter_complete_summary")
def scenario_chapter_complete_summary(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    with ctx.store() as store:
        store.repos.progress.seed_for_chapter(STUDENT_ID, CHAPTER_ID)
        rows = store.repos.progress.list_for_chapter(STUDENT_ID, CHAPTER_ID)
        for row in rows:
            store.repos.progress.mark(STUDENT_ID, int(row["kp_id"]), KPStatus.PASSED)
        chapter = store.repos.progress.chapter_progress(STUDENT_ID, CHAPTER_ID) or {}
        harness = _new_harness(store, teacher=FakeTeacher(), grader=ScriptedGrader(), planner=FakePlanner())
        out = _invoke_start(harness)
        messages = out.get("messages") or []
        summary_messages = _messages_of_kind(messages, "summary")
        summary_meta = _message_meta(summary_messages[-1]) if summary_messages else {}
        summary_content = _message_content(summary_messages[-1]) if summary_messages else ""
        session = store.repos.sessions.get(harness.session_id) or {}
        events = _db_events(store.conn, harness.session_id)
        names = [int(row["name"]) for row in events]
        memories = store.repos.memory.list(STUDENT_ID, kind=int(MemoryKind.LESSON_SUMMARY))
        summary_keys = [str(row.get("memory_key")) for row in memories]

        _api_add_credits(ctx.db_path, 1, harness.now_box[0])
        app = create_app(
            str(ctx.db_path),
            teacher=FakeTeacher(),
            grader=ScriptedGrader(),
            planner=FakePlanner(),
            now_fn=lambda: harness.now_box[0],
            trace_path=str(ctx.workdir / "api_trace.jsonl"),
            auto_seed=False,
        )
        try:
            client = TestClient(app)
            client.post("/api/auth/dev-login", json={})
            response = client.post("/api/lessons", json={"chapter_id": CHAPTER_CODE})
            api_status = response.status_code
            try:
                body = response.json()
            except Exception:
                body = {}
            api_error_code = (body.get("error") or {}).get("code") if isinstance(body, dict) else None
        finally:
            app.state.service.close()
        return {
            "interrupt_count": _interrupt_count(out),
            "chapter_complete": bool(out.get("chapter_complete")),
            "final_kp_id": out.get("kp_id"),
            "summary_message_count": len(summary_messages),
            "summary_meta_chapter_complete": bool(summary_meta.get("chapter_complete")),
            "summary_content_nonempty": bool(summary_content.strip()),
            "summary_content_has_covered": "本节覆盖" in summary_content,
            "chapter_progress_status": int(chapter.get("status") or 0),
            "session_status": int(session.get("status") or 0),
            "session_ended_reason": int(session.get("ended_reason") or 0),
            "lesson_completed_events": names.count(5),
            "lesson_timeout_events": names.count(6),
            "lesson_summary_count": len(memories),
            "lesson_summary_key_present": f"lesson_summary:{harness.session_id}" in summary_keys,
            "api_open_status": api_status,
            "api_open_error_code": api_error_code,
        }


@scenario("overdue_timeout_continue")
def scenario_overdue_timeout_continue(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    start_ms = FIXED_NOW_MS
    now_box = [start_ms + 1_000]
    with ctx.store() as store:
        harness = _new_harness(
            store,
            teacher=FakeTeacher(),
            grader=ScriptedGrader(default="correct"),
            planner=FakePlanner(),
            now_box=now_box,
            start_ms=start_ms,
            budget_s=60,
        )
        out = _invoke_start(harness)
        out, payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict)
            and p.get("type") == "student_turn"
            and p.get("last_node") == "explain_kp",
            initial_out=out,
        )
        pre_payload = payload
        harness.now_box[0] = start_ms + 60_000 + 61_000
        out = _resume(harness, {"type": "continue"})
        session = store.repos.sessions.get(harness.session_id) or {}
        events = _db_events(store.conn, harness.session_id)
        names = [int(row["name"]) for row in events]
        memories = store.repos.memory.list(STUDENT_ID, kind=int(MemoryKind.LESSON_SUMMARY))
        keys = [str(row.get("memory_key")) for row in memories]
        answers = _db_answers(store.conn)
        active_after = store.repos.sessions.get_active(STUDENT_ID, CHAPTER_ID)
        return {
            "pre_payload_type": pre_payload.get("type"),
            "pre_last_node": pre_payload.get("last_node"),
            "no_interrupt_after_continue": _payload(out) is None,
            "session_status": int(session.get("status") or 0),
            "session_ended_reason": int(session.get("ended_reason") or 0),
            "lesson_timeout_events": names.count(6),
            "lesson_completed_events": names.count(5),
            "lesson_summary_exists": f"lesson_summary:{harness.session_id}" in keys,
            "answers_count": len(answers),
            "active_after": active_after is not None,
        }


@scenario("checkpoint_resume_sqlite")
def scenario_checkpoint_resume_sqlite(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    with ctx.store() as store:
        ckpt_path = ctx.workdir / "checkpoints.sqlite"
        conn1 = sqlite3.connect(str(ckpt_path), check_same_thread=False)
        saver1 = SqliteSaver(conn1)
        saver1.setup()
        teacher1 = FakeTeacher()
        grader1 = ScriptedGrader(default="correct")
        harness1 = _new_harness(
            store,
            teacher=teacher1,
            grader=grader1,
            planner=FakePlanner(),
            checkpointer=saver1,
        )
        session_id = harness1.session_id
        thread_id = harness1.thread_id
        out = _invoke_start(harness1)
        out, before = _drive_to(
            harness1,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "practice_question",
            initial_out=out,
        )
        qid = int(before["q_id"])
        first_teacher_explain_calls = len(teacher1.explain_calls)
        harness1 = None
        saver1 = None
        conn1.close()

        conn2 = sqlite3.connect(str(ckpt_path), check_same_thread=False)
        saver2 = SqliteSaver(conn2)
        saver2.setup()
        teacher2 = FakeTeacher()
        grader2 = ScriptedGrader(default="correct")
        harness2 = _new_harness(
            store,
            teacher=teacher2,
            grader=grader2,
            planner=FakePlanner(),
            checkpointer=saver2,
            session_id=session_id,
            thread_id=thread_id,
        )
        out2 = harness2.graph.invoke(
            Command(resume={"type": "submit", "answer": _answer_for_payload(before)}),
            config=harness2.config,
        )
        after = _payload(out2)
        state_after = harness2.graph.get_state(harness2.config).values
        answers = _db_answers(store.conn)
        current_item = state_after.get("current_item_version_id")
        result = {
            "session_id": session_id,
            "first_qid": qid,
            "resumed_payload_type": after.get("type") if isinstance(after, dict) else None,
            "resumed_last_node": after.get("last_node") if isinstance(after, dict) else None,
            "resumed_grader_calls": len(grader2.calls),
            "resumed_grader_item": grader2.calls[0]["item_version_id"] if grader2.calls else None,
            "resumed_grader_item_same": bool(
                grader2.calls and int(grader2.calls[0]["item_version_id"] or 0) == qid
            ),
            "resumed_state_item_same": bool(
                current_item is not None and int(current_item) == qid
            ),
            "first_teacher_explain_calls": first_teacher_explain_calls,
            "second_teacher_explain_calls": len(teacher2.explain_calls),
            "messages_count_after_resume": len(state_after.get("messages") or []),
            "answers_count": len(answers),
            "answer_verdicts": [int(row["verdict"]) for row in answers],
            "answer_item_ids": [int(row["item_version_id"]) for row in answers],
            "answer_item_same": bool(
                len(answers) == 1 and int(answers[0]["item_version_id"]) == qid
            ),
            "answer_attempts": [int(row["attempt_no"]) for row in answers],
        }
        conn2.close()
        return result


@scenario("new_lesson_new_thread_api")
def scenario_new_lesson_new_thread_api(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    now_box = [FIXED_NOW_MS]
    _api_add_credits(ctx.db_path, 10, now_box[0])
    teacher = FakeTeacher()
    app = create_app(
        str(ctx.db_path),
        teacher=teacher,
        grader=ScriptedGrader(default="correct"),
        planner=FakePlanner(),
        now_fn=lambda: now_box[0],
        ping_interval_s=0.2,
        trace_path=str(ctx.workdir / "api_trace.jsonl"),
        auto_seed=False,
    )
    client = TestClient(app)
    try:
        login = client.post("/api/auth/dev-login", json={})
        if login.status_code != 200:
            raise EvalScenarioError(f"dev-login 失败 HTTP {login.status_code}")
        opened1_resp = client.post("/api/lessons", json={"chapter_id": CHAPTER_CODE})
        if opened1_resp.status_code != 200:
            raise EvalScenarioError(f"open lesson1 失败 HTTP {opened1_resp.status_code}: {opened1_resp.text}")
        opened1 = opened1_resp.json()
        lesson1_id = str(opened1["lesson_id"])

        def run_turn(lesson_id: str, action: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
            response = client.post(
                f"/api/lessons/{lesson_id}/turn", json={"action": action}
            )
            if response.status_code != 200:
                raise EvalScenarioError(
                    f"turn {action.get('type')} 失败 HTTP {response.status_code}: {response.text[:200]}"
                )
            events = _parse_sse(response.text)
            snapshot = events[-1].get("snapshot", {}) if events else {}
            return events, snapshot

        events1, snap1 = run_turn(lesson1_id, _api_action("start", 1))
        prompt1 = snap1.get("prompt") or {}
        ends_at = int((snap1.get("lesson") or {}).get("ends_at_ms") or 0)
        now_box[0] = ends_at + 61_000
        events_end, snap_end = run_turn(
            lesson1_id, _api_action("continue", int(snap1.get("version") or 2))
        )

        opened2_resp = client.post("/api/lessons", json={"chapter_id": CHAPTER_CODE})
        if opened2_resp.status_code != 200:
            raise EvalScenarioError(f"open lesson2 失败 HTTP {opened2_resp.status_code}: {opened2_resp.text}")
        opened2 = opened2_resp.json()
        lesson2_id = str(opened2["lesson_id"])
        snap2_open = opened2.get("snapshot") or {}
        events2, snap2_start = run_turn(lesson2_id, _api_action("start", 1))

        conn = sqlite3.connect(str(ctx.db_path))
        conn.row_factory = sqlite3.Row
        try:
            sessions = [
                dict(row)
                for row in conn.execute(
                    "SELECT id, status FROM lesson_session ORDER BY id"
                ).fetchall()
            ]
            log_sessions = [
                int(row[0])
                for row in conn.execute(
                    "SELECT DISTINCT lesson_session_id FROM turn_log ORDER BY lesson_session_id"
                ).fetchall()
            ]
        finally:
            conn.close()
        kps_open = (snap2_open.get("progress") or {}).get("kps") or []
        kp1_status = kps_open[0].get("status") if kps_open else None
        session_ids = [int(row["id"]) for row in sessions]
        return {
            "lesson1_id": lesson1_id,
            "lesson2_id": lesson2_id,
            "new_lesson_id_differs": lesson1_id != lesson2_id,
            "lesson1_prompt_stage": prompt1.get("stage"),
            "lesson1_ended_status": snap_end.get("status"),
            "lesson1_ended_prompt_kind": (snap_end.get("prompt") or {}).get("kind"),
            "lesson2_created": bool(opened2.get("created")),
            "lesson2_open_prompt_is_none": snap2_open.get("prompt") is None,
            "lesson2_open_version": snap2_open.get("version"),
            "lesson2_open_timeline_len": len(snap2_open.get("timeline") or []),
            "lesson2_after_start_timeline_len": len(snap2_start.get("timeline") or []),
            "lesson2_after_start_prompt_stage": (snap2_start.get("prompt") or {}).get("stage"),
            "lesson2_kp1_status_after_open": kp1_status,
            "session_count": len(sessions),
            "session_statuses": [int(row["status"]) for row in sessions],
            "thread_ids_distinct": len({f"2:1:{sid}" for sid in session_ids}) == len(session_ids),
            "turn_log_session_ids": log_sessions,
            "turn_log_sessions_match": set(log_sessions) == set(session_ids),
            "lesson2_events_have_prompt": any(e.get("type") == "prompt" for e in events2),
        }
    finally:
        client.close()
        app.state.service.close()


@scenario("worked_example_skip")
def scenario_worked_example_skip(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    teacher = FakeTeacher()
    grader = ScriptedGrader(default="correct")
    planner = FakePlanner()
    with ctx.store() as store:
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        out, example_payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "example_question",
            initial_out=out,
        )
        out = _resume(harness, {"type": "skip"})
        practice_payload = _payload(out)
        state = harness.graph.get_state(harness.config).values
        solution_messages = _messages_of_kind(state.get("messages") or [], "solution")
        solution_texts = [_message_content(message) for message in solution_messages]
        answers = _db_answers(store.conn)
        progress = _progress_fields(_progress_row(store, 1))
        return {
            "example_qid": int(example_payload["q_id"]),
            "example_payload_keys": sorted(example_payload.keys()),
            "payload_has_solution": bool(
                "solution" in example_payload
                or "answer" in example_payload
                or "solution_steps" in example_payload
            ),
            "after_skip_payload_type": (
                practice_payload.get("type") if isinstance(practice_payload, dict) else None
            ),
            "solution_message_count": len(solution_messages),
            "solution_has_steps": any("解题步骤" in text for text in solution_texts),
            "solution_has_reference": any("参考答案" in text for text in solution_texts),
            "answers_count": len(answers),
            "progress_evidence_n": progress.get("evidence_n", 0),
            "current_kp_status": progress.get("status"),
        }


# ---------------------------------------------------------------------------
# LLM 边界 / 判分 scenario runners
# ---------------------------------------------------------------------------


@scenario("planner_fallback_malformed")
def scenario_planner_fallback_malformed(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    provider = ScriptedProvider(text="{not valid json")
    gateway = LLMGateway(
        provider,
        max_retries=1,
        retry_delay_s=0,
        trace_sink=ctx.trace_sink,
    )
    planner = LLMPlanner(gateway)
    teacher = FakeTeacher()
    grader = ScriptedGrader(default="correct")
    with ctx.store() as store:
        harness = _new_harness(store, teacher=teacher, grader=grader, planner=planner)
        out = _invoke_start(harness)
        out, payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict)
            and p.get("type") == "student_turn"
            and p.get("last_node") == "explain_kp",
            initial_out=out,
        )
        state = harness.graph.get_state(harness.config).values
        segments = state.get("explain_segments") or []
        context_pack = state.get("context_pack") or {}
        blocks = context_pack.get("blocks") or []
        allowed = {
            int(block["id"])
            for block in blocks
            if isinstance(block, dict) and block.get("id") is not None
        }
        covered: set[int] = set()
        for segment in segments:
            if not isinstance(segment, dict):
                continue
            for value in segment.get("block_ids") or []:
                try:
                    covered.add(int(value))
                except (TypeError, ValueError):
                    pass
        calls = [e for e in ctx.trace_events if e.get("type") == "llm_call"]
        parse_errors = [
            e for e in ctx.trace_events if e.get("type") == "llm_parse_error"
        ]
        errors = [e for e in calls if e.get("error")] + parse_errors
        return {
            "kp_id": state.get("kp_id"),
            "segment_count": len(segments),
            "covered_all_blocks": bool(allowed) and allowed == covered,
            "segments_valid_shape": all(
                isinstance(segment, dict)
                and segment.get("segment_id")
                and segment.get("block_ids")
                for segment in segments
            ),
            "llm_calls": len(calls),
            "trace_error_count": len(errors),
            "parse_error_trace_count": len(parse_errors),
            "planner_purpose_seen": any(
                (e.get("purpose") or "") == "explain_plan" for e in calls
            ),
            "provider_complete_calls": len(provider.complete_calls),
            "interrupt_type": payload.get("type"),
            "interrupt_last_node": payload.get("last_node"),
            "teacher_explain_calls": len(teacher.explain_calls),
        }


@scenario("explain_fallback_llm_error")
def scenario_explain_fallback_llm_error(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    provider = ScriptedProvider(
        text="",
        chunks=["unused"],
        fail_times=1,
        retryable=False,
        error_message="explain provider timeout",
    )
    gateway = LLMGateway(
        provider,
        max_retries=1,
        retry_delay_s=0,
        trace_sink=ctx.trace_sink,
    )
    teacher = LLMTeacher(gateway)
    with ctx.store() as store:
        harness = _new_harness(
            store,
            teacher=teacher,
            grader=ScriptedGrader(default="correct"),
            planner=FakePlanner(),
        )
        out = _invoke_start(harness)
        out, payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict)
            and p.get("type") == "student_turn"
            and p.get("last_node") == "explain_kp",
            initial_out=out,
        )
        state = harness.graph.get_state(harness.config).values
        explain_messages = _messages_of_kind(state.get("messages") or [], "explain")
        contents = [_message_content(message) for message in explain_messages]
        calls = [e for e in ctx.trace_events if e.get("type") == "llm_call"]
        errors = [e for e in calls if e.get("error")]
        return {
            "interrupt_type": payload.get("type"),
            "interrupt_last_node": payload.get("last_node"),
            "explain_message_count": len(explain_messages),
            "explain_text_nonempty": any(bool(text.strip()) for text in contents),
            "explain_contains_fallback": any(
                _message_meta(message).get("incomplete") and _message_content(message).strip()
                for message in explain_messages
            ),
            "llm_calls": len(calls),
            "trace_error_count": len(errors),
            "explain_purpose_seen": any((e.get("purpose") or "") == "explain" for e in calls),
            "provider_stream_calls": len(provider.stream_calls),
        }


@scenario("followup_fallback_llm_error")
def scenario_followup_fallback_llm_error(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    def complete_fn(request: LLMRequest) -> LLMResponse:
        return LLMResponse(
            text="老师反馈内容。",
            model="eval-fake-model",
            usage=_make_usage(prompt_tokens=4, completion_tokens=2, cost=0.0001),
        )

    def stream_fn(request: LLMRequest):
        if (request.metadata or {}).get("purpose") == "followup":
            raise LLMError("followup timeout", retryable=False)
        return iter(["讲解内容。"])

    provider = ScriptedProvider(complete_fn=complete_fn, stream_fn=stream_fn)
    gateway = LLMGateway(
        provider,
        max_retries=1,
        retry_delay_s=0,
        trace_sink=ctx.trace_sink,
    )
    teacher = LLMTeacher(gateway)
    with ctx.store() as store:
        harness = _new_harness(
            store,
            teacher=teacher,
            grader=ScriptedGrader(default="correct"),
            planner=FakePlanner(),
        )
        out = _invoke_start(harness)
        out, practice_payload = _drive_to(
            harness,
            lambda p, _o: isinstance(p, dict) and p.get("type") == "practice_question",
            initial_out=out,
        )
        qid = int(practice_payload["q_id"])
        db_before = _db_baseline(store.conn)
        out = _resume(harness, {"type": "question", "text": "为什么用这个公式？"})
        after_payload = _payload(out)
        db_after = _db_baseline(store.conn)
        followup_messages = _messages_of_kind(out.get("messages") or [], "followup")
        followup_text = (
            _message_content(followup_messages[-1]) if followup_messages else ""
        )
        calls = [e for e in ctx.trace_events if e.get("type") == "llm_call"]
        followup_errors = [
            e
            for e in calls
            if e.get("error") and (e.get("purpose") or "") == "followup"
        ]
        return {
            "first_qid": qid,
            "after_payload_type": (
                after_payload.get("type") if isinstance(after_payload, dict) else None
            ),
            "returned_same_qid": bool(
                isinstance(after_payload, dict)
                and after_payload.get("type") == "practice_question"
                and int(after_payload.get("q_id", -1)) == qid
            ),
            "db_unchanged": db_before == db_after,
            "answers_count": len(_db_answers(store.conn)),
            "followup_message_count": len(followup_messages),
            "followup_text": followup_text,
            "followup_contains_fallback": "暂时没法回答" in followup_text,
            "llm_calls": len(calls),
            "trace_error_count": len(followup_errors),
            "followup_purpose_error_seen": len(followup_errors) >= 1,
            "provider_stream_calls": len(provider.stream_calls),
        }


@scenario("gateway_retry")
def scenario_gateway_retry(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    provider = ScriptedProvider(
        text="ok",
        fail_times=1,
        retryable=True,
        cost=0.0002,
        prompt_tokens=4,
        completion_tokens=2,
    )
    gateway = LLMGateway(
        provider,
        max_retries=1,
        retry_delay_s=0,
        trace_sink=ctx.trace_sink,
    )
    response = gateway.complete(
        LLMRequest(
            messages=[{"role": "user", "content": "ping"}],
            metadata={"purpose": "eval_retry", "trace_id": "eval-trace"},
        )
    )
    calls = [e for e in ctx.trace_events if e.get("type") == "llm_call"]
    errors = [e for e in calls if e.get("error")]
    successes = [e for e in calls if not e.get("error")]
    success_costs = [event_cost_rmb(e) for e in successes]
    return {
        "text": response.text,
        "provider_calls": len(provider.complete_calls),
        "llm_calls": len(calls),
        "error_trace_count": len(errors),
        "success_trace_count": len(successes),
        "last_fallback": bool(calls[-1].get("fallback")) if calls else None,
        "success_cost_known": bool(success_costs) and all(c is not None for c in success_costs),
        "success_cost_rmb": sum(c for c in success_costs if c is not None),
        "response_cost_rmb": usage_cost_rmb(response.usage),
        "prompt_tokens": int(successes[-1].get("prompt_tokens") or 0) if successes else 0,
        "completion_tokens": int(successes[-1].get("completion_tokens") or 0) if successes else 0,
    }


@scenario("gateway_fallback")
def scenario_gateway_fallback(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    primary = ScriptedProvider(
        text="unused",
        fail_times=5,
        retryable=True,
        error_message="primary timeout",
        cost=0.0,
    )
    fallback = ScriptedProvider(text="fallback-ok", cost=0.0005)
    gateway = LLMGateway(
        primary,
        fallback_provider=fallback,
        max_retries=1,
        retry_delay_s=0,
        trace_sink=ctx.trace_sink,
    )
    response = gateway.complete(
        LLMRequest(
            messages=[{"role": "user", "content": "ping"}],
            metadata={"purpose": "eval_fallback", "trace_id": "eval-trace"},
        )
    )
    calls = [e for e in ctx.trace_events if e.get("type") == "llm_call"]
    return {
        "text": response.text,
        "primary_calls": len(primary.complete_calls),
        "fallback_calls": len(fallback.complete_calls),
        "llm_calls": len(calls),
        "error_trace_count": len([e for e in calls if e.get("error")]),
        "fallback_trace_count": len([e for e in calls if e.get("fallback")]),
        "last_fallback": bool(calls[-1].get("fallback")) if calls else None,
        "success_cost_rmb": event_cost_rmb(calls[-1]) if calls else None,
        "response_cost_rmb": usage_cost_rmb(response.usage),
    }


@scenario("gateway_cost_cap")
def scenario_gateway_cost_cap(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    """测试 LLMGateway 的 RMB cost cap（调用前累计成本检查）。"""
    params = case.params or {}
    cap = float(params.get("cap_rmb", 0.001))
    call_cost = float(params.get("call_cost_rmb", 0.0006))
    signature = inspect_signature(LLMGateway.__init__)
    cap_kwargs: dict[str, Any] = {}
    for candidate in ("max_cost_rmb", "cost_cap_rmb", "budget_rmb"):
        if candidate in signature:
            cap_kwargs[candidate] = cap
            break
    if not cap_kwargs:
        raise EvalScenarioError(
            "LLMGateway 尚未暴露 cost cap 构造参数（期望 max_cost_rmb / LLM_MAX_COST_RMB）"
        )
    provider = ScriptedProvider(
        text="costed",
        cost=call_cost,
        prompt_tokens=10,
        completion_tokens=5,
    )
    gateway = LLMGateway(
        provider,
        max_retries=0,
        retry_delay_s=0,
        trace_sink=ctx.trace_sink,
        **cap_kwargs,
    )
    raised_error: LLMError | None = None
    completed = 0
    for _ in range(4):
        try:
            gateway.complete(
                LLMRequest(
                    messages=[{"role": "user", "content": "ping"}],
                    metadata={"purpose": "eval_cost_cap", "trace_id": "eval-trace"},
                )
            )
            completed += 1
        except LLMError as exc:
            raised_error = exc
            break
        except Exception as exc:  # noqa: BLE001
            raised_error = LLMError(str(exc), retryable=False)
            break
    calls = [e for e in ctx.trace_events if e.get("type") == "llm_call"]
    cap_events = [
        e for e in ctx.trace_events if e.get("type") == "cost_cap_exceeded"
    ]
    return {
        "cap_rmb": cap,
        "provider_calls": len(provider.complete_calls),
        "completed_calls": completed,
        "stopped": raised_error is not None,
        "error_text": str(raised_error) if raised_error else None,
        "llm_calls": len(calls),
        "cost_rmb_total": sum(
            c for c in (event_cost_rmb(e) for e in calls) if c is not None
        ),
        "cost_cap_trace_count": len(cap_events),
        "spent_cost_rmb": float(getattr(gateway, "spent_cost_rmb", 0.0) or 0.0),
        "remaining_cost_rmb": getattr(gateway, "remaining_cost_rmb", None),
    }


def inspect_signature(fn: Any) -> set[str]:
    import inspect

    try:
        return set(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        return set()


# ---------------------------------------------------------------------------
# M1a 有界 tool 切片 scenarios（确定性 fake provider，不访问网络）
# ---------------------------------------------------------------------------


def _tool_material_for_kp(
    store,
    kp_id: int,
    *,
    drop_equations: bool = True,
    drop_formula_blocks: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    kp = store.repos.content.kp(kp_id)
    if kp is None:
        raise EvalScenarioError(f"seed knowledge_point {kp_id} 不存在")
    blocks = store.repos.content.blocks(kp_id)
    equations = store.repos.content.equations(kp_id)
    visuals = store.repos.content.visuals(kp_id)
    if drop_formula_blocks:
        blocks = [
            block
            for block in blocks
            if int(block.get("kind", 2) or 0) != 6
            and "=" not in str(block.get("text") or "")
        ]
    if drop_equations:
        equations = []
    segment = {
        "segment_id": f"{kp_id}:s1",
        "title": str(kp.get("title") or ""),
        "goal": "eval tool slice",
        "block_ids": [
            int(block["id"]) for block in blocks if block.get("id") is not None
        ],
    }
    material = {
        "subject": store.repos.content.subject(CHAPTER_ID) or {},
        "kp": kp,
        "segment": segment,
        "blocks": blocks,
        "equations": equations,
        "visuals": visuals,
        "weak_kps": [],
    }
    return kp, material


@scenario("explain_tool_slice")
def scenario_explain_tool_slice(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    """M1a explain 有界 tool 切片：真实 LLMTeacher + Gateway + tools 执行器。"""
    params = case.params or {}
    behavior = str(params.get("behavior") or "formula_needed")
    default_kp = 7 if behavior == "no_tool" else 8
    kp_id = int(params.get("kp_id", default_kp))
    topic = str(params.get("topic") or "energy kWh")
    formula_line = "W (kWh) = P (kW) × t (h)"
    formula_text = (
        f"根据公式 {formula_line}，电能（electrical energy）等于功率乘时间。"
    )
    concept_text = "RCD 检测火线与零线的电流差，动作很快，用来保护人身安全。"

    with ctx.store() as store:
        kp, material = _tool_material_for_kp(store, kp_id)
        # 初始 planning 响应
        plan_usage = _make_usage(prompt_tokens=8, completion_tokens=4, cost=0.0001)

        def complete_fn(request: LLMRequest) -> LLMResponse:
            if behavior == "no_tool":
                return LLMResponse(
                    text=concept_text,
                    model="eval-fake-model",
                    usage=plan_usage,
                    finish_reason="stop",
                )
            if behavior == "unknown_tool":
                tool_calls = [
                    ToolCall(id="call_denied", name="delete_answers", arguments="{}")
                ]
            elif behavior == "invalid_args":
                tool_calls = [
                    ToolCall(
                        id="call_bad_args",
                        name="lookup_formula",
                        arguments=json.dumps({"topic": 123, "extra": True}),
                    )
                ]
            else:
                tool_calls = [
                    ToolCall(
                        id="call_formula",
                        name="lookup_formula",
                        arguments=json.dumps({"topic": topic}, ensure_ascii=False),
                    )
                ]
            return LLMResponse(
                text="",
                model="eval-fake-model",
                usage=plan_usage,
                finish_reason="tool_calls",
                tool_calls=tool_calls,
            )

        def stream_fn(request: LLMRequest) -> Iterable[str]:
            if behavior == "formula_needed":
                return [
                    "根据公式 ",
                    formula_line,
                    "，电能（electrical energy）等于功率乘时间。",
                ]
            if behavior == "ungrounded":
                return ["由公式 ", "E = mc^3", " 可以解释本段。"]
            return ["这一段的公式暂时无法核对，", "我们先按材料理解概念。"]

        provider = ScriptedProvider(
            complete_fn=complete_fn,
            stream_fn=stream_fn,
            supports_tools=True,
            cost=0.0001,
            prompt_tokens=8,
            completion_tokens=4,
        )
        gateway = LLMGateway(
            provider,
            max_retries=1,
            retry_delay_s=0,
            trace_sink=ctx.trace_sink,
        )
        teacher_kwargs: dict[str, Any] = {"explain_tools": True}
        if behavior == "timeout":
            def slow_lookup(args: dict[str, Any], _ctx: ToolContext) -> dict[str, Any]:
                import time as _time

                _time.sleep(0.05)
                return {"count": 1, "results": [], "grounded": True}

            teacher_kwargs["tool_timeout_s"] = 0.002
            teacher_kwargs["tool_registry"] = {"lookup_formula": slow_lookup}
        teacher = LLMTeacher(gateway, **teacher_kwargs)
        chunks: list[str] = []
        explanation = teacher.explain_stream(
            kp,
            material,
            {
                "trace_id": f"eval-tool-{case.id}",
                "kp_id": kp_id,
                "db_path": str(ctx.db_path),
            },
            0,
            chunks.append,
        )
        events = list(ctx.trace_events)
        summary = teacher.last_tool_summary or {}
        tool_call_events = [e for e in events if e.get("type") == "tool_call"]
        tool_result_events = [e for e in events if e.get("type") == "tool_result"]
        tool_denied_events = [e for e in events if e.get("type") == "tool_denied"]
        tool_error_events = [e for e in events if e.get("type") == "tool_error"]
        summary_events = [
            e for e in events if e.get("type") == "explain_tool_summary"
        ]
        llm_calls = [e for e in events if e.get("type") == "llm_call"]
        selected_tools = list(summary.get("tool_names") or [])
        error_codes = list(summary.get("error_codes") or [])
        steps = int(summary.get("steps") or 0)
        tool_called = bool(summary.get("tool_called"))
        grounded = summary.get("grounded")
        ungrounded_detected = bool(summary.get("ungrounded_detected"))
        fallback_used = bool(summary.get("fallback_used"))
        fallback = summary.get("fallback")

        if behavior == "formula_needed":
            selection_correct = (
                selected_tools == ["lookup_formula"]
                and summary.get("tool_ok") is True
                and len(tool_result_events) == 1
                and len(tool_call_events) == 1
            )
        elif behavior == "no_tool":
            selection_correct = (
                not tool_called
                and int(summary.get("tool_calls_requested") or 0) == 0
                and len(tool_call_events) == 0
            )
        elif behavior == "unknown_tool":
            selection_correct = (
                selected_tools == ["delete_answers"]
                and len(tool_denied_events) == 1
                and len(tool_result_events) == 0
                and summary.get("tool_ok") is False
            )
        elif behavior == "invalid_args":
            selection_correct = (
                selected_tools == ["lookup_formula"]
                and "invalid_args" in error_codes
                and len(tool_error_events) == 1
                and len(tool_result_events) == 0
                and len(tool_denied_events) == 0
            )
        elif behavior == "timeout":
            selection_correct = (
                selected_tools == ["lookup_formula"]
                and "timeout" in error_codes
                and len(tool_error_events) == 1
                and len(tool_result_events) == 0
            )
        elif behavior == "ungrounded":
            selection_correct = (
                selected_tools == ["lookup_formula"]
                and len(tool_result_events) == 1
                and ungrounded_detected
                and bool(grounded)
                and fallback_used
            )
        else:
            raise EvalScenarioError(f"未知 tool slice behavior: {behavior}")

        final_text = str(explanation.text or "")
        return {
            "behavior": behavior,
            "kp_id": kp_id,
            "explanation_text": final_text,
            "explanation_text_len": len(final_text),
            "explanation_nonempty": bool(final_text.strip()),
            "stream_chunks": chunks,
            "stream_chunk_count": len(chunks),
            "streamed_text": "".join(chunks),
            "stream_matches_explanation": "".join(chunks) == final_text,
            "tool_called": tool_called,
            "selected_tools": selected_tools,
            "tool_call_count": len(tool_call_events),
            "tool_result_count": len(tool_result_events),
            "tool_denied_count": len(tool_denied_events),
            "tool_error_count": len(tool_error_events),
            "tool_calls_requested": int(summary.get("tool_calls_requested") or 0),
            "tool_ok": summary.get("tool_ok"),
            "tool_error_codes": error_codes,
            "steps": steps,
            "max_steps": int(summary.get("max_steps") or 2),
            "steps_within_max": steps <= 2,
            "llm_calls": len(llm_calls),
            "tool_selection_correct": selection_correct,
            "grounded": grounded,
            "model_grounded": bool(grounded) and not ungrounded_detected,
            "ungrounded_detected": ungrounded_detected,
            "formula_used": bool(summary.get("formula_used")),
            "fallback": fallback,
            "fallback_used": fallback_used,
            "summary_event_count": len(summary_events),
            "foreign_formula_removed": "mc^3" not in final_text,
            "tool_slice_case": True,
            "secret_leaked": _env_secret_leaked(final_text)
            or _env_secret_leaked(ctx.trace_events),
        }


@scenario("grader_numeric_multifield")
def scenario_grader_numeric_multifield(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    provider = ScriptedProvider(text="should-not-be-called")
    gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=ctx.trace_sink)
    grader = LLMGrader(gateway)
    with ctx.store() as store:
        item = store.repos.items.by_version_id(9)
        if item is None:
            raise EvalScenarioError("seed item_version 9 不存在")
        submissions = {
            "correct": json.dumps({"R": "4.04", "P": "36.2", "W": "8640"}, ensure_ascii=False),
            "partial": json.dumps({"R": "4.0", "P": "99", "W": "8640"}, ensure_ascii=False),
            "incorrect": json.dumps({"R": "0", "P": "0", "W": "0"}, ensure_ascii=False),
            "empty": "",
        }
        results: dict[str, Any] = {}
        for name, submitted in submissions.items():
            result = grader(item, submitted, trace_id="eval-numeric")
            results[name] = {
                "verdict": int(result.verdict),
                "score": result.score,
                "detail": result.detail,
            }
        return {
            **results,
            "grader_calls": len(results),
            "provider_complete_calls": len(provider.complete_calls),
            "llm_calls": len([e for e in ctx.trace_events if e.get("type") == "llm_call"]),
        }


@scenario("grader_short_text_judge")
def scenario_grader_short_text_judge(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    with ctx.store() as store:
        item = store.repos.items.by_version_id(10)
        if item is None or not str(item.get("answer") or "").strip():
            raise EvalScenarioError("seed short_text item_version 10 不存在或缺少参考答案")

        def run_grade(provider: ScriptedProvider, submitted: str):
            gateway = LLMGateway(provider, retry_delay_s=0, trace_sink=ctx.trace_sink)
            grader = LLMGrader(gateway)
            return grader(item, submitted, trace_id="eval-judge")

        correct_provider = ScriptedProvider(
            text=json.dumps(
                {"verdict": "correct", "score": 0.9, "detail": "要点齐全"},
                ensure_ascii=False,
            ),
            cost=0.0001,
        )
        correct = run_grade(correct_provider, "sample student answer")

        incorrect_provider = ScriptedProvider(
            text=json.dumps(
                {"verdict": "incorrect", "score": 0.1, "detail": "缺少关键点"},
                ensure_ascii=False,
            ),
            cost=0.0001,
        )
        incorrect = run_grade(incorrect_provider, "sample student answer")

        malformed_provider = ScriptedProvider(text="this is not json", cost=0.0001)
        malformed = run_grade(malformed_provider, "sample student answer")

        empty_provider = ScriptedProvider(text="should-not-be-called")
        empty = run_grade(empty_provider, "")

        request = correct_provider.complete_calls[0] if correct_provider.complete_calls else None
        purpose = None
        response_format = None
        payload_obj: dict[str, Any] = {}
        system_prompt = ""
        if request is not None:
            purpose = (request.metadata or {}).get("purpose")
            response_format = request.response_format
            if request.messages:
                system_prompt = request.messages[0].get("content", "")
            if len(request.messages) > 1:
                try:
                    parsed = json.loads(request.messages[1].get("content", ""))
                    if isinstance(parsed, dict):
                        payload_obj = parsed
                except json.JSONDecodeError:
                    payload_obj = {}
        return {
            "item_version_id": 10,
            "correct": {
                "verdict": int(correct.verdict),
                "score": correct.score,
                "detail": correct.detail,
            },
            "incorrect": {
                "verdict": int(incorrect.verdict),
                "score": incorrect.score,
                "detail": incorrect.detail,
            },
            "malformed": {
                "verdict": int(malformed.verdict),
                "score": malformed.score,
                "detail": malformed.detail,
            },
            "empty": {
                "verdict": int(empty.verdict),
                "score": empty.score,
                "detail": empty.detail,
            },
            "judge_purpose": purpose,
            "judge_response_format": response_format,
            "judge_payload_keys": sorted(payload_obj.keys()),
            "judge_payload_has_reference": bool(payload_obj.get("reference_answer")),
            "judge_payload_has_student": "student_answer" in payload_obj,
            "judge_payload_has_stem": "stem" in payload_obj,
            "judge_system_prompt_len": len(system_prompt),
            "correct_provider_calls": len(correct_provider.complete_calls),
            "incorrect_provider_calls": len(incorrect_provider.complete_calls),
            "malformed_provider_calls": len(malformed_provider.complete_calls),
            "empty_provider_calls": len(empty_provider.complete_calls),
            "llm_calls": len([e for e in ctx.trace_events if e.get("type") == "llm_call"]),
        }


# ---------------------------------------------------------------------------
# Live scenarios（仅 --live）
# ---------------------------------------------------------------------------


def _live_components(ctx: EvalContext):
    api_config.load_env_file()
    ready, missing = api_config.llm_config_status()
    if not ready:
        raise EvalScenarioError(
            "live 模式需要完整 LLM 配置，缺少：" + ", ".join(missing)
        )
    return build_llm_components(trace_sink=ctx.trace_sink)


@scenario("live_explain_start", live=True)
def scenario_live_explain_start(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    components = _live_components(ctx)
    now_box = [FIXED_NOW_MS]
    _api_add_credits(ctx.db_path, 10, now_box[0])
    app = create_app(
        str(ctx.db_path),
        teacher=components.teacher,
        grader=components.grader,
        planner=components.planner,
        now_fn=lambda: now_box[0],
        ping_interval_s=0.2,
        trace_path=str(ctx.workdir / "api_trace.jsonl"),
        auto_seed=False,
    )
    client = TestClient(app)
    try:
        login = client.post("/api/auth/dev-login", json={})
        if login.status_code != 200:
            raise EvalScenarioError(f"dev-login 失败 HTTP {login.status_code}")
        opened_resp = client.post("/api/lessons", json={"chapter_id": CHAPTER_CODE})
        if opened_resp.status_code != 200:
            raise EvalScenarioError(f"open lesson 失败 HTTP {opened_resp.status_code}")
        lesson_id = str(opened_resp.json()["lesson_id"])
        turn_resp = client.post(
            f"/api/lessons/{lesson_id}/turn",
            json={"action": _api_action("start", 1)},
        )
        if turn_resp.status_code != 200:
            raise EvalScenarioError(f"turn 失败 HTTP {turn_resp.status_code}")
        events = _parse_sse(turn_resp.text)
        snapshot = events[-1].get("snapshot", {}) if events else {}
        prompt = snapshot.get("prompt") or {}
        timeline = snapshot.get("timeline") or []
        deltas = [str(e.get("text") or "") for e in events if e.get("type") == "stream_delta"]
        timeline_text = str((timeline[-1] if timeline else {}).get("text") or "")
        llm_calls = [e for e in ctx.trace_events if e.get("type") == "llm_call"]
        return {
            "http_status": turn_resp.status_code,
            "prompt_kind": prompt.get("kind"),
            "prompt_stage": prompt.get("stage"),
            "stream_delta_count": len(deltas),
            "stream_text_len": len("".join(deltas)),
            "timeline_count": len(timeline),
            "timeline_text_len": len(timeline_text),
            "llm_calls": len(llm_calls),
            "secret_leaked": _env_secret_leaked(events) or _env_secret_leaked(ctx.trace_events),
        }
    finally:
        client.close()
        app.state.service.close()


@scenario("live_hint_guard", live=True)
def scenario_live_hint_guard(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    components = _live_components(ctx)
    with ctx.store() as store:
        item = store.repos.items.by_version_id(9)
        kp = store.repos.content.kp(1)
        if item is None or kp is None:
            raise EvalScenarioError("seed 内容缺少 item 9 / kp 1")
        material = {
            "subject": store.repos.content.subject(CHAPTER_ID) or {},
            "kp": kp,
            "blocks": store.repos.content.blocks(1),
            "equations": store.repos.content.equations(1),
            "visuals": store.repos.content.visuals(1),
        }
        text = generate_hint(
            item=item,
            kp=kp,
            material=material,
            state={"trace_id": "eval-live-hint"},
            hint_level=1,
            teacher=components.teacher,
            trace_id="eval-live-hint",
        )
        calls = [e for e in ctx.trace_events if e.get("type") == "llm_call"]
        return {
            "hint_nonempty": bool(str(text or "").strip()),
            "hint_len": len(str(text or "")),
            "leak_detected": _hint_leak_detected(str(text or ""), item),
            "llm_calls": len(calls),
            "hint_purpose_seen": any((e.get("purpose") or "") == "hint" for e in calls),
            "secret_leaked": _env_secret_leaked(str(text or "")) or _env_secret_leaked(ctx.trace_events),
        }


@scenario("live_short_text_judge", live=True)
def scenario_live_short_text_judge(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    components = _live_components(ctx)
    with ctx.store() as store:
        item = store.repos.items.by_version_id(10)
        if item is None:
            raise EvalScenarioError("seed item_version 10 不存在")
        submitted = str(item.get("answer") or "sample student answer").strip()
        result = components.grader(item, submitted, trace_id="eval-live-judge")
        calls = [e for e in ctx.trace_events if e.get("type") == "llm_call"]
        verdict = int(result.verdict)
        return {
            "verdict": verdict,
            "score": result.score,
            "detail_len": len(str(result.detail or "")),
            "verdict_valid": verdict in (0, 1, 2, 3),
            "graded": verdict in (0, 1, 3),
            "llm_calls": len(calls),
            "judge_purpose_seen": any((e.get("purpose") or "") == "judge" for e in calls),
            "secret_leaked": _env_secret_leaked(ctx.trace_events),
        }


@scenario("live_explain_tool_slice", live=True)
def scenario_live_explain_tool_slice(case: EvalCase, ctx: EvalContext) -> dict[str, Any]:
    """可选 live：真实 LLMTeacher explain（tool 默认开启）走一次有界 tool 切片。"""
    components = _live_components(ctx)
    with ctx.store() as store:
        kp, material = _tool_material_for_kp(
            store,
            8,
            drop_equations=True,
            drop_formula_blocks=True,
        )
        chunks: list[str] = []
        explanation = components.teacher.explain_stream(
            kp,
            material,
            {
                "trace_id": "eval-live-tool",
                "kp_id": 8,
                "db_path": str(ctx.db_path),
            },
            0,
            chunks.append,
        )
        summary = getattr(components.teacher, "last_tool_summary", None) or {}
        events = list(ctx.trace_events)
        llm_calls = [e for e in events if e.get("type") == "llm_call"]
        summary_events = [
            e for e in events if e.get("type") == "explain_tool_summary"
        ]
        tool_call_events = [e for e in events if e.get("type") == "tool_call"]
        tool_result_events = [e for e in events if e.get("type") == "tool_result"]
        tool_error_events = [
            e for e in events if e.get("type") in ("tool_error", "tool_denied")
        ]
        text = str(explanation.text or "")
        steps = int(summary.get("steps") or 0)
        return {
            "explanation_nonempty": bool(text.strip()),
            "explanation_len": len(text),
            "stream_chunk_count": len(chunks),
            "streamed_len": len("".join(chunks)),
            "tool_enabled": bool(summary.get("enabled")),
            "tool_called": bool(summary.get("tool_called")),
            "selected_tools": list(summary.get("tool_names") or []),
            "tool_ok": summary.get("tool_ok"),
            "tool_call_count": len(tool_call_events),
            "tool_result_count": len(tool_result_events),
            "tool_error_count": len(tool_error_events),
            "tool_calls_requested": int(summary.get("tool_calls_requested") or 0),
            "tool_error_codes": list(summary.get("error_codes") or []),
            "model_grounded": bool(summary.get("grounded"))
            and not bool(summary.get("ungrounded_detected")),
            "grounded": summary.get("grounded"),
            "grounding_checked": bool(summary.get("grounding_checked")),
            "formula_used": bool(summary.get("formula_used")),
            "ungrounded_detected": bool(summary.get("ungrounded_detected")),
            "fallback": summary.get("fallback"),
            "fallback_used": bool(summary.get("fallback_used")),
            "steps": steps,
            "max_steps": int(summary.get("max_steps") or 2),
            "steps_within_max": steps <= 2,
            "llm_calls": len(llm_calls),
            "tool_summary_event_count": len(summary_events),
            "tool_slice_case": True,
            "tool_selection_correct": None,
            "secret_leaked": _env_secret_leaked(text)
            or _env_secret_leaked(ctx.trace_events),
        }


# ---------------------------------------------------------------------------
# Case runner / CLI
# ---------------------------------------------------------------------------


def _classify_exception(exc: BaseException) -> str:
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, AssertionError):
        return "assertion"
    if isinstance(exc, LLMError):
        return "llm_error"
    return "scenario_error"


def _run_case(
    case: EvalCase,
    template_db: Path,
    *,
    repeat_index: int = 0,
    verbose: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    started = time.perf_counter()
    workdir_obj = tempfile.TemporaryDirectory(prefix="ait-eval-")
    workdir = Path(workdir_obj.name)
    db_path = workdir / "ch23.sqlite"
    shutil.copyfile(template_db, db_path)
    ctx = EvalContext(case=case, workdir=workdir, db_path=db_path)
    observation: dict[str, Any] = {}
    try:
        try:
            observation = SCENARIOS[case.scenario].fn(case, ctx)
            if not isinstance(observation, dict):
                raise EvalScenarioError("scenario 必须返回 dict observation")
            failures = evaluate_expectations(case, observation)
            status = "pass" if not failures else "fail"
            failure_class = None if status == "pass" else "assertion"
            failure_detail = (
                None
                if status == "pass"
                else _redact("; ".join(failures))
            )
            checks_total = len(case.expect)
            checks_passed = checks_total - len(failures)
        except Exception as exc:  # noqa: BLE001 - eval harness 必须记录失败而不是崩
            observation = {}
            status = "fail"
            failure_class = _classify_exception(exc)
            failure_detail = _redact(f"{type(exc).__name__}: {exc}")
            checks_total = len(case.expect)
            checks_passed = 0
        latency_ms = round((time.perf_counter() - started) * 1000, 3)
        trace = summarize_trace_events(ctx.trace_events)
        result = {
            "id": case.id,
            "name": case.name,
            "category": case.category,
            "tags": list(case.tags),
            "mode": case.mode,
            "scenario": case.scenario,
            "repeat": repeat_index,
            "status": status,
            "failure_class": failure_class,
            "failure_detail": failure_detail,
            "checks_total": checks_total,
            "checks_passed": checks_passed,
            "latency_ms": latency_ms,
            "cost_rmb": trace["cost_rmb"],
            "cost_known": trace["cost_known"],
            "cost_unknown_calls": trace["cost_unknown_calls"],
            "llm_calls": trace["llm_calls"],
            "prompt_tokens": trace["prompt_tokens"],
            "completion_tokens": trace["completion_tokens"],
            "total_tokens": trace["total_tokens"],
            "weight": case.weight,
            "exercises_failure_class": case.failure_class,
        }
        for key in (
            "tool_slice_case",
            "tool_selection_correct",
            "grounded",
            "ungrounded_detected",
            "fallback_used",
            "steps",
            "max_steps",
            "tool_calls_requested",
            "tool_denied_count",
            "tool_error_count",
            "selected_tools",
            "tool_called",
        ):
            if key in observation:
                result[key] = observation[key]
        if not verbose:
            observation = {}
        return result, observation
    finally:
        workdir_obj.cleanup()


def run_case(
    case: EvalCase,
    template_db: Path,
    *,
    repeat_index: int = 0,
) -> dict[str, Any]:
    result, _observation = _run_case(case, template_db, repeat_index=repeat_index)
    return result


def run_cases(
    cases: list[EvalCase],
    *,
    repeat: int = 1,
    verbose: bool = False,
    progress: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    if repeat < 1:
        raise EvalCaseError("repeat 必须 >= 1")
    started = time.perf_counter()
    results: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="ait-eval-template-") as tmp:
        template_db = Path(tmp) / "template_ch23.sqlite"
        seed_ch23(template_db)
        for repeat_idx in range(repeat):
            for case in cases:
                result, observation = _run_case(
                    case, template_db, repeat_index=repeat_idx, verbose=verbose
                )
                results.append(result)
                if progress is not None:
                    progress(result, observation)
    duration_ms = round((time.perf_counter() - started) * 1000, 3)
    summary = summarize_results(results)
    return {
        "schema_version": 1,
        "currency": "RMB",
        "duration_ms": duration_ms,
        "summary": summary,
        "results": results,
    }


def _format_case_line(result: dict[str, Any]) -> str:
    tag = "PASS" if result["status"] == "pass" else "FAIL"
    repeat_suffix = (
        f" r{int(result.get('repeat', 0)) + 1}" if int(result.get("repeat", 0)) else ""
    )
    cost = result.get("cost_rmb")
    if cost is None:
        cost_text = "unknown"
    elif result.get("cost_known", True):
        cost_text = f"{float(cost):.6f}"
    else:
        cost_text = f"{float(cost):.6f}(partial/unknown={int(result.get('cost_unknown_calls') or 0)})"
    line = (
        f"{tag}  [{result['category']}] {result['id']}{repeat_suffix}  "
        f"latency={float(result['latency_ms']):.1f}ms  "
        f"cost_rmb={cost_text}  calls={int(result.get('llm_calls') or 0)}  "
        f"checks={int(result.get('checks_passed') or 0)}/{int(result.get('checks_total') or 0)}"
    )
    if result["status"] != "pass":
        line += f"  failure_class={result.get('failure_class')}"
    return line


def _format_summary(payload: dict[str, Any]) -> str:
    summary = payload["summary"]
    latency = summary["latency_ms"]
    cost = summary["cost_rmb"]
    lines = [
        (
            f"Summary: total={summary['total']} passed={summary['passed']} "
            f"failed={summary['failed']} pass_rate={summary['pass_rate'] * 100:.2f}% "
            f"weighted_pass_rate={summary['weighted_pass_rate'] * 100:.2f}% "
            f"assertions={summary['assertions_checked']}"
        ),
        (
            f"Latency (ms): total={latency['total']:.3f} avg={latency['avg']:.3f} "
            f"max={latency['max']:.3f} p95={latency['p95']:.3f}"
        ),
        (
            f"Cost (RMB): total={cost['total']:.6f} avg_per_case={cost['avg_per_case']:.6f} "
            f"known_cases={cost['known_cases']} unknown_cases={cost['unknown_cases']} "
            f"calls={cost['calls']} unknown_calls={cost['unknown_calls']} "
            f"tokens={cost['prompt_tokens']}/{cost['completion_tokens']}/{cost['total_tokens']}"
        ),
    ]
    if summary["failure_classes"]:
        failure_text = ", ".join(
            f"{name}={count}" for name, count in sorted(summary["failure_classes"].items())
        )
    else:
        failure_text = "none"
    lines.append(f"Failure classes: {failure_text}")
    coverage = summary.get("failure_class_coverage") or {}
    if coverage:
        coverage_text = ", ".join(
            f"{name}={bucket['passed']}/{bucket['total']}"
            for name, bucket in sorted(coverage.items())
        )
    else:
        coverage_text = "none"
    lines.append(f"Reliability failure-class coverage: {coverage_text}")
    tool = summary.get("tool_slice") or {}
    if tool.get("cases"):
        selection_text = (
            f"{tool['tool_selection_accuracy'] * 100:.2f}%"
            if tool.get("selection_cases")
            else "n/a"
        )
        lines.append(
            "Tool slice: "
            f"cases={tool['cases']} "
            f"selection_accuracy={selection_text} "
            f"groundedness={tool['groundedness_rate'] * 100:.2f}% "
            f"model_groundedness={tool['model_groundedness_rate'] * 100:.2f}% "
            f"fallback_rate={tool['fallback_rate'] * 100:.2f}% "
            f"steps_avg={tool['steps_avg']:.2f} steps_max={tool['steps_max']}/{tool['max_steps']} "
            f"tool_calls={tool['tool_calls_total']} denied={tool['tool_denied_total']} "
            f"errors={tool['tool_error_total']}"
        )
    lines.append(f"Duration: {payload['duration_ms']:.1f}ms")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.eval",
        description="T7 Eval harness：离线确定性 eval + 可选 live 真实 provider",
    )
    parser.add_argument(
        "--cases",
        default=DEFAULT_CASES_GLOB,
        help=f"案例 YAML 文件、目录或 glob（默认 {DEFAULT_CASES_GLOB}）",
    )
    parser.add_argument(
        "--tag",
        action="append",
        default=None,
        help="按 tag 过滤（可重复/逗号分隔；匹配任意一个）",
    )
    parser.add_argument(
        "--case",
        dest="case_ids",
        action="append",
        default=None,
        help="按 case id 过滤（可重复/逗号分隔）",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="同时运行 mode=live 的真实 LLM 案例（需要 .env 配置；有界调用）",
    )
    parser.add_argument(
        "--json-out",
        "--out",
        dest="json_out",
        default=None,
        help="写出汇总 JSON 的路径（不自动写入仓库）",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="输出每个 case 的 observation 摘要（脱敏/截断）",
    )
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="每个 case 重复运行次数（默认 1）",
    )
    return parser


def _flatten_multi(values: list[str] | None) -> list[str]:
    if not values:
        return []
    result: list[str] = []
    for value in values:
        for part in str(value).split(","):
            part = part.strip()
            if part:
                result.append(part)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.repeat < 1:
        print("eval 错误：--repeat 必须 >= 1", file=sys.stderr)
        return 2
    tags = _flatten_multi(args.tag)
    case_ids = _flatten_multi(args.case_ids)
    try:
        all_cases = load_cases(args.cases)
        selected = select_cases(all_cases, tags=tags, case_ids=case_ids, live=args.live)
    except EvalCaseError as exc:
        print(f"eval 案例错误：{_redact(str(exc))}", file=sys.stderr)
        return 2
    if not selected:
        if not args.live and any(case.mode == "live" for case in all_cases):
            print(
                "eval 错误：选中的都是 live 案例，请加 --live（并配置 .env）",
                file=sys.stderr,
            )
        else:
            print("eval 错误：没有匹配的案例", file=sys.stderr)
        return 2
    has_live = any(case.mode == "live" for case in selected)
    if has_live:
        api_config.load_env_file()
        ready, missing = api_config.llm_config_status()
        if not ready:
            print(
                "eval 错误：--live 需要完整 LLM 配置，缺少：" + ", ".join(missing),
                file=sys.stderr,
            )
            return 2
    if args.verbose:
        print(f"selected {len(selected)} case(s): " + ", ".join(c.id for c in selected))

    def on_progress(result: dict[str, Any], observation: dict[str, Any]) -> None:
        print(_format_case_line(result))
        if result["status"] != "pass" and result.get("failure_detail"):
            detail = str(result["failure_detail"])
            print(f"      detail: {detail[:800]}")
        if args.verbose and observation:
            try:
                dumped = json.dumps(observation, ensure_ascii=False, default=str)
            except Exception:
                dumped = str(observation)
            print(f"      observation: {_redact(dumped)[:1000]}")

    payload = run_cases(
        selected,
        repeat=args.repeat,
        verbose=args.verbose,
        progress=on_progress,
    )
    payload["mode"] = "live" if has_live else "offline"
    print(_format_summary(payload))
    if args.json_out:
        out_path = Path(args.json_out)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError as exc:
            print(f"eval 错误：写 json-out 失败：{_redact(str(exc))}", file=sys.stderr)
            return 2
        print(f"JSON summary written: {out_path}")
    return 0 if payload["summary"]["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
