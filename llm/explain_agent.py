"""M1a 有界 explain tool agent：轻量 grounding 检查、确定性 fallback 与常量。

不引入 LangGraph/DeepAgents；只提供可测试的纯函数，由 `LLMTeacher.explain_stream`
执行最多 2 步（model → tool? → model）的有界循环。
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

MAX_EXPLAIN_STEPS = 2
MAX_TOOL_CALLS = 1
EXPLAIN_TOOL_NAME = "lookup_formula"

_SUPERSCRIPT_MAP = {
    "⁰": "^0",
    "¹": "^1",
    "²": "^2",
    "³": "^3",
    "⁴": "^4",
    "⁵": "^5",
    "⁶": "^6",
    "⁷": "^7",
    "⁸": "^8",
    "⁹": "^9",
}

# 归一化后的公式原子字符（不含中文/空白）。
_FORMULA_ATOM = r"a-z0-9^+\-/.()δθαβγλμπωΩ%|\\[\]"
_FORMULA_EQ_RE = re.compile(
    rf"(?<![<>=!])[a-z0-9^+\-/.()δθαβγλμπωΩ%|\[\]]*=(?!=)[a-z0-9^+\-/.()δθαβγλμπωΩ%|\[\]]*"
)


def normalize_formula_text(value: Any) -> str:
    """公式归一化：小写、统一符号、去掉空白/上下标装饰/乘号，便于一致性比较。"""
    text = str(value or "")
    for sup, replacement in _SUPERSCRIPT_MAP.items():
        text = text.replace(sup, replacement)
    text = unicodedata.normalize("NFKC", text).lower()
    text = (
        text.replace("−", "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace("×", "")
        .replace("·", "")
        .replace("⋅", "")
        .replace("*", "")
        .replace("÷", "/")
        .replace("$", "")
        .replace("\\", "")
    )
    for ch in (" ", "\t", "\n", "\r", "{", "}", "_"):
        text = text.replace(ch, "")
    return text


def _formula_lines_from_text(text: Any) -> list[str]:
    lines: list[str] = []
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if line and "=" in line:
            lines.append(line)
    return lines


def collect_allowed_formulas(
    material: Mapping[str, Any] | None,
    tool_data: Any = None,
) -> list[str]:
    """收集当前讲解允许引用的公式行（材料 equations/blocks + 工具结果）。

    只做文本行提取；不读取任何题目答案/学生数据。
    """
    lines: list[str] = []
    seen: set[str] = set()

    def add(line: str) -> None:
        cleaned = line.strip()
        if not cleaned:
            return
        key = normalize_formula_text(cleaned)
        if not key or key in seen:
            return
        seen.add(key)
        lines.append(cleaned)

    if isinstance(material, Mapping):
        for row in material.get("equations") or []:
            if isinstance(row, Mapping):
                body = (
                    row.get("body")
                    or row.get("plain")
                    or row.get("text")
                    or row.get("latex")
                    or ""
                )
            else:
                body = str(row or "")
            for line in _formula_lines_from_text(body):
                add(line)
        for block in material.get("blocks") or []:
            if not isinstance(block, Mapping):
                continue
            if int(block.get("kind", 2) or 0) == 6 or "=" in str(block.get("text") or ""):
                for line in _formula_lines_from_text(block.get("text") or block.get("tex")):
                    add(line)
    if isinstance(tool_data, Mapping):
        for key in ("results",):
            for item in tool_data.get(key) or []:
                if not isinstance(item, Mapping):
                    continue
                for formula in item.get("formulas") or []:
                    for line in _formula_lines_from_text(formula):
                        add(line)
                text = item.get("text") or item.get("plain") or ""
                if not item.get("formulas"):
                    for line in _formula_lines_from_text(text):
                        add(line)
        if not tool_data.get("results"):
            for formula in tool_data.get("formulas") or []:
                for line in _formula_lines_from_text(formula):
                    add(line)
    return lines


_UNIT_PAREN_RE = re.compile(r"\(([a-z]{1,4})\)")


def _add_expression_forms(
    expressions: dict[str, str], expression: str, original: str
) -> None:
    """记录表达式及去掉括号单位标注（如 (kWh)）后的等价写法。"""
    if not expression or "=" not in expression:
        return
    expressions.setdefault(expression, original)
    stripped = _UNIT_PAREN_RE.sub("", expression)
    if stripped and stripped != expression and "=" in stripped:
        expressions.setdefault(stripped, original)


def _build_allowed_expressions(lines: Iterable[str]) -> list[tuple[str, str]]:
    """由公式行构造可匹配表达式（整行 + 链式等式两两组合，双向）。"""
    expressions: dict[str, str] = {}
    for line in lines:
        full = normalize_formula_text(line)
        if "=" not in full:
            continue
        _add_expression_forms(expressions, full, line)
        for form in (full, _UNIT_PAREN_RE.sub("", full)):
            if "=" not in form:
                continue
            terms = [normalize_formula_text(part) for part in form.split("=")]
            terms = [term for term in terms if term]
            for i in range(len(terms)):
                for j in range(i + 1, len(terms)):
                    left, right = terms[i], terms[j]
                    expressions.setdefault(f"{left}={right}", line)
                    expressions.setdefault(f"{right}={left}", line)
    # 长表达式优先，避免短表达式先替换后留下残片。
    return sorted(expressions.items(), key=lambda item: -len(item[0]))


def check_grounding(
    text: str,
    allowed_formulas: Iterable[str] | Mapping[str, Any] | None,
    *,
    require_formula: bool = False,
) -> dict[str, Any]:
    """轻量确定性 grounding 检查。

    规则：
    - 解释中的公式必须能在 allowed formulas（材料 + 工具结果）中匹配到；
    - 允许空白、×/·、上下标写法差异（归一化后比较）；
    - 匹配不到的 `=` 公式视为 ungrounded（防止模型编造公式）；
    - 返回 `grounded: bool`、`formula_used`、`used_formulas`、
      `ungrounded_formulas`。没有任何公式且不要求公式时仍算 grounded。
    """
    if isinstance(allowed_formulas, Mapping):
        allowed_list: list[str] = []
        for row in allowed_formulas.get("equations") or []:
            if isinstance(row, Mapping):
                body = row.get("body") or row.get("plain") or row.get("text") or ""
            else:
                body = str(row or "")
            allowed_list.extend(_formula_lines_from_text(body))
    else:
        allowed_list = [str(item) for item in (allowed_formulas or []) if str(item).strip()]

    expressions = _build_allowed_expressions(allowed_list)
    normalized_text = normalize_formula_text(text)
    work = normalized_text
    used: list[str] = []
    for expression, original in expressions:
        if expression and expression in work:
            if original not in used:
                used.append(original)
            work = work.replace(expression, "§")

    ungrounded: list[str] = []
    for match in _FORMULA_EQ_RE.finditer(work):
        candidate = match.group(0)
        if "=" not in candidate:
            continue
        left, _, right = candidate.partition("=")
        if not left or not right:
            continue
        if not any(ch.isalpha() and ord(ch) < 128 for ch in candidate):
            continue
        if candidate not in ungrounded:
            ungrounded.append(candidate)

    formula_used = bool(used)
    grounded = not ungrounded and (formula_used or not require_formula)
    return {
        "grounded": grounded,
        "formula_used": formula_used,
        "used_formulas": used[:8],
        "ungrounded_formulas": ungrounded[:8],
        "allowed_count": len(allowed_list),
    }


def deterministic_fallback_explanation(
    kp: Mapping[str, Any] | None,
    allowed_formulas: Iterable[str] | None = None,
) -> str:
    """确定性讲解 fallback：只用允许的教材公式，不编造公式/答案。"""
    title = ""
    if isinstance(kp, Mapping):
        title = str(kp.get("title") or kp.get("anchor") or "").strip()
    title = title or "当前知识点"
    formulas: list[str] = []
    for line in allowed_formulas or []:
        cleaned = str(line or "").strip()
        if cleaned and "=" in cleaned and cleaned not in formulas:
            formulas.append(cleaned)
        if len(formulas) >= 3:
            break
    if formulas:
        formula_text = "；".join(formulas)
        return (
            f"我们先按教材内容梳理「{title}」：{formula_text}。"
            "请先认清每个符号的含义和适用条件，再结合本段内容理解。"
        )
    return (
        f"我们先梳理「{title}」的要点：结合本段材料理解概念和适用条件；"
        "暂时没有可核对的公式，不凭空写出新公式。"
    )
