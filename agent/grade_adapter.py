"""规则判分适配层 —— 复用 ai-teacher-extract/grade.py，不重写。

约定：grade.py 对 text / 无法解析的题返回 needs_llm，本层原样透传。
M1 不接 LLM judge，这类题会被跳过（不计分）。
"""
from __future__ import annotations

import importlib.util
import os

_GRADE_PY = os.path.expanduser("~/projects/ai-teacher-extract/grade.py")


def _load_grade_module():
    if not os.path.exists(_GRADE_PY):
        raise FileNotFoundError(
            f"找不到 {_GRADE_PY}。规则判分依赖 ai-teacher-extract/grade.py。")
    spec = importlib.util.spec_from_file_location("_ate_grade", _GRADE_PY)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 {_GRADE_PY}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class RuleGrader:
    """把 question 行转成 Spec，再调 grade()。

    缓存 spec：同一道题反复做时不必重建。
    """

    def __init__(self, grade_py: str = _GRADE_PY):
        global _GRADE_PY
        _GRADE_PY = grade_py
        self.g = _load_grade_module()
        self._cache: dict[str, object] = {}

    def _spec(self, q: dict):
        qid = q["q_id"]
        if qid not in self._cache:
            # grade.py 的 build_spec 接受 (id, question, answer, question_tex, answer_tex, kind)
            row = (qid, q.get("question"), q.get("answer"),
                   q.get("question_tex"), q.get("answer_tex"), q.get("kind"))
            try:
                self._cache[qid] = self.g.build_spec(row)
            except Exception:            # noqa: BLE001 — 解析失败一律降级
                self._cache[qid] = None
        return self._cache[qid]

    def __call__(self, q: dict, submitted: str) -> dict:
        sp = self._spec(q)
        if sp is None:
            return {"verdict": "needs_llm", "detail": "spec_build_failed"}
        try:
            return self.g.grade(sp, submitted)
        except Exception as e:           # noqa: BLE001
            return {"verdict": "needs_llm", "detail": f"grade_error:{e}"}
