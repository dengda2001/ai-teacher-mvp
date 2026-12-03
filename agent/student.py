"""合成学生 —— 带隐藏真实掌握度。

存在的意义不是"模拟用户"，是**提供 ground truth**：
    学生的真值 mastery 是预设的，loop 测出来的 mastery 应该收敛到它。
    这就是这个骨架第一个可验证的命题。

用法：
    stu = SyntheticStudent(true_mastery={"#heat": 0.9, "#fuse": 0.3}, seed=7)
"""
from __future__ import annotations

import random
import re


_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")


def _to_float(s: str) -> float | None:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


class SyntheticStudent:
    def __init__(self, true_mastery: dict[str, float] | None = None,
                 default: float = 0.6, seed: int | None = None,
                 think_base: float = 20.0, lookup=None):
        self.true_mastery = true_mastery or {}
        self.default = default
        self.rng = random.Random(seed)
        self.think_base = think_base
        # lookup(q_id|example_id) -> 标准答案。eval 时由 run.py 注入 DB 查询。
        self.lookup = lookup

    def _p(self, action: dict) -> float:
        kp = action.get("kp") or action.get("kp_id") or ""
        anchor = kp.split("#")[-1]
        return self.true_mastery.get(anchor, self.default)

    def answer(self, action: dict) -> tuple[str, float]:
        """返回 (提交内容, 思考秒数)。"""
        p = self._p(action)
        think = max(3.0, self.think_base * self.rng.uniform(0.4, 2.0) * (1.6 - p))

        q = action.get("question") or ""
        ans = action.get("answer") or ""
        if not ans and self.lookup:
            ans = self.lookup(action.get("q_id") or action.get("example_id")) or ""

        # 有一次真的答对；否则给一个"看起来像"的错答案
        if self.rng.random() < p:
            return (ans or self._guess_numeric(q) or "I think it is correct."), think

        return self._wrong(ans, q), think

    def _guess_numeric(self, q: str) -> str:
        nums = _NUM.findall(q)
        return nums[-1] if nums else ""

    def _wrong(self, ans: str, q: str) -> str:
        """错答案要可被判分器识别为 incorrect，但不能是无意义字符串。"""
        m = _NUM.search(ans or "")
        if m:
            v = _to_float(m.group())
            if v is None:
                return "not sure"
            # 典型学生错误：漏掉平方、单位换算错、差一个数量级
            choice = self.rng.choice(["half", "double", "off10", "sign"])
            if choice == "half":
                v = v / 2
            elif choice == "double":
                v = v * 2
            elif choice == "off10":
                v = v * 10
            else:
                v = -v
            return f"{v:g}"
        nums = _NUM.findall(q)
        if nums:
            base = _to_float(nums[-1])
            if base is not None:
                return f"{base * self.rng.choice([0.5, 2.0, 10.0]):g}"
        return "not sure"
