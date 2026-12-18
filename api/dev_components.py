"""无 LLM 环境下的确定性开发兜底组件（server 启动时使用；测试可直接注入自己的 fake）。"""
from __future__ import annotations

import json
import re
from typing import Any, Callable

from runtime.teaching.contracts import Explanation, GradeResult


def _split_chunks(text: str, size: int = 28) -> list[str]:
    if not text:
        return []
    return [text[i : i + size] for i in range(0, len(text), size)]


class DevTeacher:
    def explain(self, kp, material, state, strategy):
        return Explanation(text=self._explain_text(kp, material), strategy=strategy)

    @staticmethod
    def _explain_text(kp: dict[str, Any], material: dict[str, Any]) -> str:
        blocks = material.get("blocks") or []
        texts = []
        for block in blocks:
            text = str(block.get("text") or "").strip()
            if text:
                texts.append(text.replace("\n", " "))
        equations = []
        for row in material.get("equations") or []:
            text = str(row.get("plain") or row.get("body") or "").strip()
            if text:
                equations.append(text.replace("\n", " "))
        parts = []
        title = str((kp or {}).get("title") or "").strip()
        if title:
            parts.append(f"我们来学习：{title}。")
        if texts:
            parts.append(" ".join(texts)[:280])
        if equations:
            parts.append("相关公式：" + "；".join(equations[:2]))
        return " ".join(parts) or (title or "这一段的讲解。")

    def explain_stream(self, kp, material, state, strategy, on_chunk: Callable[[str], None]):
        text = self._explain_text(kp, material)
        for chunk in _split_chunks(text):
            on_chunk(chunk)
        return Explanation(text=text, strategy=strategy)

    def feedback(self, item, submitted, result, *, trace_id=None):
        detail = getattr(result, "detail", "") or ""
        if detail:
            return detail
        verdict = int(getattr(result, "verdict", 5))
        if verdict == 1:
            return "答对了，继续下一题。"
        if verdict in (2, 4):
            return "这道题暂时无法自动判定，已记录、不计分。"
        return "这次还没完全正确，看看反馈后再试一次。"

    def answer(self, question, kp, material, state):
        return self._answer_text(question)

    @staticmethod
    def _answer_text(question: str) -> str:
        return (
            f"关于「{question.strip()[:80]}」：先回到这一节的核心定义和公式，"
            "按题意逐步写出已知量、公式和单位；如果还不清楚，可以继续问具体哪一步。"
        )

    def answer_stream(self, question, kp, material, state, on_chunk: Callable[[str], None]):
        text = self._answer_text(question)
        for chunk in _split_chunks(text):
            on_chunk(chunk)
        return text

    def hint(self, item, kp, material, state, hint_level):
        title = str((kp or {}).get("title") or "当前知识点")
        if hint_level <= 1:
            return f"先回顾「{title}」里的关键公式和已知条件，注意题目中的单位换算。"
        if hint_level == 2:
            return "把题目给出的物理量逐一代入公式，并检查每个量的单位是否统一。"
        return "先算中间量，再代入下一步公式；最后核对数量级和有效数字。"


class DevPlanner:
    def plan_segments(self, kp, material, state, strategy):
        blocks = material.get("blocks") or []
        groups = [blocks[i : i + 3] for i in range(0, len(blocks), 3)] or [[]]
        return [
            {
                "segment_id": f"seg:{index}",
                "title": f"第 {index + 1} 段",
                "block_ids": [
                    int(block["id"]) for block in group if block.get("id") is not None
                ],
                "goal": f"学习 {str((kp or {}).get('title') or '当前知识点')} 的第 {index + 1} 部分",
            }
            for index, group in enumerate(groups[:4])
        ]


_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip().replace(",", ""))
    except ValueError:
        match = _NUMBER_RE.search(str(value))
        return float(match.group(0)) if match else None


class DevGrader:
    """离线规则判分：numeric 按 answer_spec 容差；short_text 做宽松关键词匹配。"""

    def __call__(self, item, submitted, *, trace_id=None):
        answer_type = int(item.get("answer_type", 3))
        if answer_type == 0:
            return self._grade_numeric(item, submitted)
        if answer_type == 3:
            return self._grade_short_text(item, submitted)
        return GradeResult(verdict=2, score=None, detail=f"暂不支持 answer_type={answer_type}")

    def _grade_numeric(self, item, submitted):
        if not str(submitted).strip():
            return GradeResult(verdict=0, score=0.0, detail="空答案")
        try:
            spec = json.loads(item.get("answer_spec") or "{}")
        except json.JSONDecodeError:
            spec = {}
        fields = spec.get("fields") or spec.get("values") or []
        if not fields:
            return GradeResult(verdict=2, score=None, detail="numeric 题缺少 fields")
        try:
            data = json.loads(submitted)
            if not isinstance(data, dict):
                data = str(submitted)
        except (json.JSONDecodeError, TypeError):
            data = str(submitted)
        if not isinstance(data, dict):
            if len(fields) == 1:
                data = {str(fields[0].get("key")): data}
            else:
                return GradeResult(verdict=2, score=None, detail="numeric 提交不是多字段 JSON")
        correct = 0
        wrong: list[str] = []
        for field in fields:
            key = field.get("key") or field.get("label")
            expected = _as_float(field.get("value"))
            got = _as_float(data.get(str(key)))
            tolerance = abs(float(field.get("tolerance") or 0.0))
            if expected is not None and got is not None and abs(got - expected) <= tolerance + 1e-9:
                correct += 1
            else:
                wrong.append(str(key))
        total = len(fields)
        score = correct / total if total else 0.0
        if correct == total:
            return GradeResult(verdict=1, score=score, detail="全部正确")
        if correct == 0:
            return GradeResult(verdict=0, score=0.0, detail=f"需检查字段：{', '.join(wrong)}")
        return GradeResult(verdict=3, score=score, detail=f"需检查字段：{', '.join(wrong)}")

    def _grade_short_text(self, item, submitted):
        text = str(submitted or "").strip()
        if not text:
            return GradeResult(verdict=0, score=0.0, detail="空答案")
        reference = str(item.get("answer") or "").strip()
        if not reference:
            return GradeResult(verdict=2, score=None, detail="参考答案为空")
        tokens = {
            token.lower()
            for token in re.findall(r"[A-Za-z]{3,}|[一-鿿]{2,}", reference)
        }
        lowered = text.lower()
        if not tokens or any(token in lowered for token in tokens):
            return GradeResult(verdict=1, score=1.0, detail="回答覆盖了关键要点")
        return GradeResult(
            verdict=0,
            score=0.0,
            detail="回答未覆盖参考答案的关键要点，请参考反馈再试一次。",
        )
