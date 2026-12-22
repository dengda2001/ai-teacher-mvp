"""Offline evidence for reviewing extracted answer keys, never a student grader."""

import ast
import json
import math
import operator
import re

LABELS = {
    "numeric_spec_missing": "数值题缺有效评分值",
    "numeric_spec_invalid": "评分值格式异常",
    "numeric_unit_suspect": "单位疑似运算符、指数或正文",
    "numeric_unit_mismatch": "评分单位与同字段解答单位不同，请核对换算",
    "numeric_value_mismatch": "评分值与同字段解答不一致",
    "numeric_operand": "疑似把算式操作数当成结果",
    "numeric_multiple_results": "同名量有多个结果，请核对分问",
    "numeric_calc_mismatch": "算式与标注结果不符，请核对舍入及原文",
    "numeric_group_truncated": "评分值疑似仅保留千位分组的末段",
    "numeric_flattened": "疑似分式或数字排版丢失",
}

_BAD_UNIT = re.compile(
    r"[/×÷*+−=²³-]+|check|therefor[e]?|gives|thus|neither|for|keep|answer|times",
    re.IGNORECASE,
)
_RESULT = re.compile(
    r"\s*(?P<number>[+−-]?(?:\d{1,3}(?: \d{3})+|\d+)(?:\.\d+)?)"
    r"\s*(?P<unit>[A-Za-zΩμ°%]+[²³]?)?(?=\s*(?:$|[.,](?!\d)|;))"
)
_FIELD = re.compile(r"(?<!\w)([A-Za-zΔ][A-Za-z0-9_]{0,15})\s*$")
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv}


def _calculate(expr: str) -> tuple[float, list[float]] | None:
    # Only small decimal literals, four binary operators, unary signs and parentheses.
    if len(expr) > 140 or not re.fullmatch(r"[0-9.()+*/ -]+", expr):
        return None
    if not re.search(r"[+*/-]", expr):
        return None
    numbers = []

    def walk(node):
        if isinstance(node, ast.Constant) and type(node.value) in (float, int):
            value = float(node.value)
            numbers.append(value)
            return value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return (-1 if isinstance(node.op, ast.USub) else 1) * walk(node.operand)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.left), walk(node.right))
        raise ValueError

    try:
        value = walk(ast.parse(expr, mode="eval").body)
    except (ArithmeticError, SyntaxError, ValueError):
        return None
    if math.isfinite(value) and len(numbers) > 1:
        return value, numbers
    return None


def _equations(answer):
    parts = answer.translate(str.maketrans("×÷−", "*/-")).split("=")
    for i, left in enumerate(parts[:-1]):
        expr = re.sub(r"(?<=\d) (?=\d{3}\b)", "", left.strip())
        result = _RESULT.match(parts[i + 1])
        if not result or not (computed := _calculate(expr)):
            continue
        field = _FIELD.search(parts[i - 1]) if i else None
        raw = result["number"].replace(" ", "")
        reported = float(raw)
        if not math.isfinite(reported):
            continue
        calculated, operands = computed
        if result["unit"] == "%" and not math.isclose(calculated, reported):
            if math.isclose(calculated * 100, reported):
                calculated = calculated * 100
        # Permit rounding to the last printed decimal, but no unit conversions.
        tolerance = 0.5 * 10 ** -len(raw.partition(".")[2]) if "." in raw else 0
        same = math.isclose(calculated, reported, abs_tol=tolerance + 1e-10, rel_tol=1e-12)
        yield dict(expression=expr, calculated=calculated, reported=reported,
                   unit=result["unit"] or "", field=field[1] if field else None,
                   status="consistent" if same else "mismatch", operands=operands)


def _values(spec, flags):
    try:
        rows = json.loads(spec.get("value_list") or "[]") if spec else []
        if not isinstance(rows, list):
            raise ValueError
        for row in rows:
            if not isinstance(row, list) or len(row) != 3:
                raise ValueError
            name, value, unit = row
            if not (isinstance(name, (str, type(None))) and isinstance(unit, (str, type(None)))
                    and type(value) in (int, float) and math.isfinite(value)):
                raise ValueError
            yield dict(field=name, value=value, unit=(unit or "").strip())
    except (ValueError, TypeError, OverflowError, RecursionError):
        flags.add("numeric_spec_invalid")


def audit_numeric(q: dict, spec: dict | None) -> dict:
    """Unsupported equations yield no check. A clean report never authorizes release."""
    flags = set()
    answer = q.get("answer") or ""
    checks = list(_equations(answer))
    values = list(_values(spec, flags))
    if q.get("kind") == "numeric" and not values:
        flags.add("numeric_spec_missing")
    if re.search(r"\d+\.\d+\.\d+", answer):
        flags.add("numeric_flattened")
    if any(c["status"] == "mismatch" for c in checks):
        flags.add("numeric_calc_mismatch")
    for row in values:
        if row["field"] and row["unit"]:
            pattern = (rf"(?<!\w){re.escape(row['field'])}\s*=(?:[^;=]{{0,120}}?=)?"
                       rf"\s*(\d{{1,3}}(?: \d{{3}})+)\s*{re.escape(row['unit'])}(?!\w)")
            for grouped in re.findall(pattern, answer):
                if int(grouped[-3:]) == row["value"] != int(grouped.replace(" ", "")):
                    flags.add("numeric_group_truncated")
        if _BAD_UNIT.fullmatch(row["unit"]):
            flags.add("numeric_unit_suspect")
        # Avoid mapping anonymous multi-part answers by their ordinal.
        related = [c for c in checks if row["field"] and c["field"] == row["field"]]
        if not row["field"] and len(checks) == len(values) == 1:
            related = checks
        if not related:
            continue
        if len({(c["reported"], c["unit"]) for c in related}) > 1:
            flags.add("numeric_multiple_results")
        if not any(c["unit"] == row["unit"] for c in related):
            flags.add("numeric_unit_mismatch")
        if not any(math.isclose(row["value"], c["reported"]) for c in related):
            flags.add("numeric_value_mismatch")
            if any(row["value"] in c["operands"] for c in related):
                flags.add("numeric_operand")
    return dict(flags=sorted(flags), checks=checks, values=values)
