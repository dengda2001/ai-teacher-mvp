"""Prompt 加载与组合。

所有 prompt 文件都在项目根目录的 `prompts/` 下；节点/Teacher 只引用文件名，
不在 Python 里内联长 prompt。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# runtime/teaching/prompts.py -> 项目根目录
PROMPTS_ROOT = Path(__file__).resolve().parents[2] / "prompts"

# strategy int -> prompt 文件名
STRATEGY_FILES = {
    0: "default",
    1: "worked_example",
    4: "step_by_step",
}


def read_prompt(relative_path: str) -> str:
    """读取 prompts/ 下的文件；缺失时给出明确错误。"""
    path = PROMPTS_ROOT / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"prompt 不存在：{path}")
    return path.read_text(encoding="utf-8").strip()


def _subject_file(subject_code: str | None) -> str:
    """科目 prompt 文件；只允许安全文件名，找不到就退回 generic。"""
    code = (subject_code or "generic").strip().lower()
    if code == "math":
        code = "maths"
    if not re.fullmatch(r"[a-z0-9_-]+", code):
        code = "generic"
    candidate = PROMPTS_ROOT / "teachers" / f"{code}.md"
    if candidate.is_file():
        return f"teachers/{code}.md"
    return "teachers/generic.md"


def _strategy_file(strategy: Any) -> str:
    try:
        return STRATEGY_FILES.get(int(strategy), "default")
    except (TypeError, ValueError):
        return "default"


def load_explain_prompts(
    subject_code: str | None,
    strategy: int,
    *,
    review_timeout: bool = False,
    explain_tools: bool = False,
) -> dict[str, str]:
    """加载一次讲解所需的 prompt 片段。

    返回 dict 而不是直接拼接，方便 Teacher 按自己的消息结构组装。
    `explain_tools=True` 时附加 `explain/tools.md`（M1a 有界工具策略）。
    """
    strategy_file = _strategy_file(strategy)
    result = {
        "system": read_prompt("system/base.md"),
        "teacher": read_prompt(_subject_file(subject_code)),
        "strategy": read_prompt(f"explain/strategies/{strategy_file}.md"),
    }
    if review_timeout:
        result["recap"] = read_prompt("explain/review_recap.md")
    if explain_tools:
        result["tools"] = load_explain_tools_prompt()
    return result


def load_explain_tools_prompt() -> str:
    """加载 explain 有界 tool 切片策略（只读 lookup_formula）。"""
    return read_prompt("explain/tools.md")


def compose_explain_prompt(
    subject_code: str | None,
    strategy: int,
    *,
    review_timeout: bool = False,
    explain_tools: bool = False,
) -> str:
    """把 prompt 片段按固定顺序拼成一段文本；Teacher 可直接使用。"""
    parts = load_explain_prompts(
        subject_code,
        strategy,
        review_timeout=review_timeout,
        explain_tools=explain_tools,
    )
    order = ("system", "teacher", "strategy", "tools", "recap")
    return "\n\n".join(parts[key] for key in order if key in parts)


def load_plan_prompts(
    subject_code: str | None,
    strategy: int = 0,
) -> dict[str, str]:
    """加载 explain_plan 的 prompt：system + teacher + strategy + 分段 schema。"""
    return {
        "system": read_prompt("system/base.md"),
        "teacher": read_prompt(_subject_file(subject_code)),
        "strategy": read_prompt(
            f"explain/strategies/{_strategy_file(strategy)}.md"
        ),
        "plan": read_prompt("explain/plan.md"),
    }


def load_followup_prompts(subject_code: str | None) -> dict[str, str]:
    """加载 followup_agent 的 prompt：system + teacher + 追问规则。"""
    return {
        "system": read_prompt("system/base.md"),
        "teacher": read_prompt(_subject_file(subject_code)),
        "followup": read_prompt("followup/base.md"),
    }


def load_hint_prompts(subject_code: str | None) -> dict[str, str]:
    """加载 practice hint 的 prompt：system + teacher + 分级提示规则。"""
    return {
        "system": read_prompt("system/base.md"),
        "teacher": read_prompt(_subject_file(subject_code)),
        "hint": read_prompt("hint/base.md"),
    }
