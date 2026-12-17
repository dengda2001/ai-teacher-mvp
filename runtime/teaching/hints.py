"""practice 提示生成与答案泄漏校验（纯函数，不依赖 LangGraph/DB）。

提示来源：
- 主路径：Teacher.hint（LLM，prompt 在 prompts/hint/base.md）。
- fallback：离线确定性文本，从 answer_spec 的公开字段和 solution_steps 的
  符号关系式推导；不依赖网络，不含答案数值/容差。

边界：
- 作答前不能泄漏参考答案、完整解法或可直接填写的数值。
- numeric 题：answer_spec 的 value/tolerance 任何格式都不能出现在提示里。
- short_text 题：不得照抄参考答案或 solution_steps 原句，也不得给出结果数值。
"""
from __future__ import annotations

import json
import re
from typing import Any

# 最终安全兜底：不含任何数字，避免答案值/容差误伤。
SAFE_HINT = "先回到题目，找出已知量和所求量，写出对应的公式或定义，再一步一步作答；注意单位。"

_NUMBER_RE = re.compile(
    r"[-+]?\d+(?:[   ,]\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?"
)
_ASCII_DIGIT_RE = re.compile(r"\d")
_BULLET_RE = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s*")
_COMMAND_ZH = {
    "calculate": "计算",
    "explain": "解释",
    "describe": "描述",
    "state": "说明",
    "compare": "比较",
    "give": "给出",
    "choose": "选择",
    "draw": "画图",
    "convert": "换算",
    "find": "求",
    "show": "表示",
    "list": "列出",
    "define": "定义",
    "determine": "确定",
}


def _parse_spec(item: dict[str, Any]) -> dict[str, Any]:
    """解析 answer_spec；支持 dict 或 JSON 字符串，非法时返回空 dict。"""
    value = item.get("answer_spec")
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _spec_fields(item: dict[str, Any]) -> list[dict[str, Any]]:
    """取 answer_spec 的原始字段（含 value/tolerance，仅供内部校验用）。"""
    spec = _parse_spec(item)
    fields = spec.get("fields") or spec.get("values") or []
    if not isinstance(fields, list):
        return []
    return [field for field in fields if isinstance(field, dict)]


def public_fields_from_spec(item: dict[str, Any]) -> list[dict[str, Any]]:
    """只保留可给 UI/LLM 的字段白名单；绝不返回 value/tolerance。"""
    allowed = ("key", "label", "unit", "kind")
    result: list[dict[str, Any]] = []
    for field in _spec_fields(item):
        public = {key: field[key] for key in allowed if key in field}
        if public:
            result.append(public)
    return result


def parse_solution_steps(item: dict[str, Any]) -> list[str]:
    """解析 solution_steps；支持 JSON 数组字符串。"""
    raw = item.get("solution_steps")
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return []
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            return [stripped]
        raw = parsed
    if not isinstance(raw, list):
        return []
    return [str(step).strip() for step in raw if str(step or "").strip()]


def _numbers_in(text: str) -> list[float]:
    """提取文本中的数字；兼容千位空格/逗号、小数与科学计数法。"""
    values: list[float] = []
    for match in _NUMBER_RE.finditer(text or ""):
        raw = match.group(0)
        raw = raw.replace(" ", "").replace(" ", "").replace(" ", "")
        raw = raw.replace(",", "")
        try:
            values.append(float(raw))
        except ValueError:
            continue
    return values


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _close(left: float, right: float) -> bool:
    return abs(left - right) <= max(1e-6, abs(right) * 1e-6)


def _numeric_targets(item: dict[str, Any]) -> list[float]:
    """numeric 题需要屏蔽的答案数值与容差（含常见单位缩放）。"""
    targets: list[float] = []
    for field in _spec_fields(item):
        for key in ("value", "tolerance"):
            number = _as_float(field.get(key))
            if number is None:
                continue
            # tolerance=0 很常见，屏蔽 0 会误伤所有含 0 的数字，跳过。
            if key == "tolerance" and abs(number) < 1e-12:
                continue
            targets.append(number)
            # 常见单位换算（J→kJ、J→MJ）后的答案形式也要屏蔽。
            if abs(number) >= 1000:
                targets.append(number / 1000.0)
            if abs(number) >= 1_000_000:
                targets.append(number / 1_000_000.0)
    return targets


def _answer_result_targets(item: dict[str, Any]) -> list[float]:
    """从参考答案/解答步骤里取结果数值，用于 short_text 防泄漏。"""
    targets: list[float] = []
    answer = str(item.get("answer") or "")
    stem = str(item.get("stem") or "")
    given = set()
    for number in _numbers_in(stem):
        given.add(round(number, 9))
    for number in _numbers_in(answer):
        if round(number, 9) not in given:
            targets.append(number)
    for step in parse_solution_steps(item):
        if "=" not in step:
            continue
        result_part = step.rsplit("=", 1)[-1]
        targets.extend(_numbers_in(result_part))
    return targets


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def hint_leaks_answer(text: str, item: dict[str, Any]) -> bool:
    """判断提示是否泄漏答案：数值/容差、原句、完整答案。"""
    if not text or not str(text).strip():
        return True
    item = item or {}

    # 1. numeric answer_spec：任何 value/tolerance 出现都算泄漏。
    numbers = _numbers_in(text)
    for target in _numeric_targets(item):
        if any(_close(number, target) for number in numbers):
            return True

    # 2. short_text：结果数值、参考答案原句、solution_steps 原句。
    if int(item.get("answer_type", 3) or 3) == 3:
        for target in _answer_result_targets(item):
            if any(_close(number, target) for number in numbers):
                return True

    normalized = _normalize_text(text)
    answer = _normalize_text(str(item.get("answer") or ""))
    if len(answer) >= 8 and answer in normalized:
        return True
    if len(normalized) >= 16 and normalized in answer:
        return True

    for step in parse_solution_steps(item):
        step_norm = _normalize_text(step)
        if len(step_norm) >= 12 and step_norm in normalized:
            return True
    return False


def _symbolic_cue(step: str) -> str | None:
    """从解答步骤中取不含数字的符号关系式，例如 'R = V/I'。

    含数字的步骤（可能是代入或结果）直接丢弃，避免把答案数值带进提示。
    """
    cleaned = _BULLET_RE.sub("", step.strip()).strip()
    if "=" not in cleaned:
        return None
    parts = cleaned.split("=")
    if len(parts) < 2:
        return None
    left = parts[0].strip().rstrip(",;:")
    right = parts[1].strip()
    cue = f"{left} = {right}".strip().rstrip(".,;:")
    if _ASCII_DIGIT_RE.search(cue):
        return None
    if len(cue) > 80:
        return None
    return cue or None


def _commands_from_stem(stem: str) -> list[str]:
    """从题干中提取常见命令词并转成中文，用于提示答题结构。"""
    found: list[str] = []
    lowered = (stem or "").lower()
    for word, zh in _COMMAND_ZH.items():
        if re.search(rf"\b{re.escape(word)}\b", lowered) and zh not in found:
            found.append(zh)
    return found


def _public_labels(item: dict[str, Any]) -> list[str]:
    """取字段 label/unit 用于提示“要求哪些量”；过滤掉疑似泄漏的组合。"""
    labels: list[str] = []
    for field in public_fields_from_spec(item):
        label = str(field.get("label") or field.get("key") or "").strip()
        unit = str(field.get("unit") or "").strip()
        if not label:
            continue
        text = f"{label}（{unit}）" if unit else label
        if hint_leaks_answer(text, item):
            continue
        if text not in labels:
            labels.append(text)
    return labels


def fallback_hint(
    item: dict[str, Any],
    hint_level: int,
    kp: dict[str, Any] | None = None,
) -> str:
    """确定性分级提示；保证非空且通过泄漏校验。"""
    del kp  # KP 标题当前不拼接，避免引入无关内容/误伤；保留签名便于未来扩展。
    item = item or {}
    level = max(1, int(hint_level or 1))
    fields = _spec_fields(item)
    steps = parse_solution_steps(item)
    answer_type = item.get("answer_type")
    spec_type = str(_parse_spec(item).get("type") or "").lower()
    is_numeric = (
        str(answer_type) == "0"
        or spec_type == "numeric"
        or (answer_type is None and bool(fields))
    )
    commands = _commands_from_stem(str(item.get("stem") or ""))

    cues: list[str] = []
    for step in steps:
        cue = _symbolic_cue(step)
        if cue and cue not in cues and not hint_leaks_answer(cue, item):
            cues.append(cue)
    calc_like = (
        bool(cues)
        or any(cmd in commands for cmd in ("计算", "换算", "求", "确定"))
        or any("=" in step and _numbers_in(step) for step in steps)
    )

    if is_numeric:
        labels = _public_labels(item)
        if level <= 1:
            if labels:
                text = (
                    f"先明确题目要你求的量：{'、'.join(labels[:4])}。"
                    "回到题干找出对应的已知量，并写出要用的关系式。"
                )
            else:
                text = "先明确题目要你求的量，回到题干找出对应的已知量，并写出要用的关系式。"
        elif level == 2:
            if cues:
                text = (
                    f"思路提示：先从 {cues[0]} 入手，把题干中的已知量对应到公式里；"
                    "注意单位换算和有效数字。"
                )
            else:
                text = (
                    "思路提示：先把已知量换算成统一单位，写出所求量与已知量之间的关系式，"
                    "再逐项代入计算；注意有效数字。"
                )
        else:
            if cues:
                text = (
                    f"分步提示：{'；'.join(cues[:4])}。"
                    "按这些关系式逐项计算，每一步检查单位和有效数字。"
                )
            else:
                text = (
                    "分步提示：写出所求量与已知量之间的关系式，逐项代入计算；"
                    "每一步检查单位和有效数字。"
                )
    elif calc_like:
        command_text = f"（{'、'.join(commands)}）" if commands else ""
        if level <= 1:
            text = (
                f"先读清题目要求{command_text}，找出要计算的量和已知量，"
                "回忆对应的关系式。"
            )
        elif level == 2:
            if cues:
                text = (
                    f"思路提示：先从 {cues[0]} 入手，代入题干给出的量；"
                    "写出每一步的单位和结果。"
                )
            else:
                text = (
                    "思路提示：先写出所求量与已知量之间的关系式，再代入题干给出的量；"
                    "注意单位换算和有效数字。"
                )
        else:
            if cues:
                text = (
                    f"分步提示：{'；'.join(cues[:4])}。"
                    "按这些关系式逐步计算，检查单位和有效数字。"
                )
            else:
                text = (
                    "分步提示：写出所求量与已知量之间的关系式，逐项代入计算；"
                    "每一步检查单位和有效数字。"
                )
    else:
        command_text = f"（{'、'.join(commands)}）" if commands else ""
        if level <= 1:
            text = (
                f"先圈出题目中的关键词和每个小问的要求{command_text}，"
                "明确需要解释或说明的要点。"
            )
        elif level == 2:
            text = (
                "把题目拆成几个要求点，按顺序逐点作答；"
                "每个要点先给关键词或结论，再补一句原因或例子。"
            )
        else:
            text = (
                f"逐项核对题目要求{command_text}，确保每个要点都有对应回答；"
                "表达完整、术语准确，不要遗漏条件或例子。"
            )

    if hint_leaks_answer(text, item):
        return SAFE_HINT
    return text


def generate_hint(
    *,
    item: dict[str, Any],
    kp: dict[str, Any],
    material: dict[str, Any],
    state: dict[str, Any],
    hint_level: int,
    teacher: Any | None = None,
    trace_id: str | None = None,
) -> str:
    """生成一级提示：优先 Teacher.hint，失败/空/泄漏时确定性 fallback。"""
    level = max(1, int(hint_level or 1))
    hint_fn = getattr(teacher, "hint", None) if teacher is not None else None
    if callable(hint_fn):
        teacher_state = dict(state or {})
        if trace_id is not None:
            teacher_state["trace_id"] = trace_id
        try:
            text = hint_fn(item, kp, material, teacher_state, level)
        except Exception:  # noqa: BLE001 - 提示失败不能崩图
            text = ""
        if isinstance(text, str):
            text = text.strip()
        else:
            text = ""
        if text and not hint_leaks_answer(text, item):
            return text

    text = fallback_hint(item, level, kp)
    if text and not hint_leaks_answer(text, item):
        return text
    return SAFE_HINT
