"""可插拔 LLM 后端。

M1 默认用 StubTeacher：不起 LLM，纯模板。目的是先验证管道。
M2 换成 CliTeacher（复用本机 codex / claude CLI），接口不变。
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass


class StubTeacher:
    """不起模型。把素材按要求拼出来，用于验证管道与 trace。"""

    def explain(self, kp_title: str, material: dict) -> str:
        lines = [f"【{kp_title}】"]
        for b in material["lesson_blocks"]:
            txt = (b.get("text") or "").strip().replace("\n", " ")
            if txt:
                lines.append(txt)
        for e in material["equations"]:
            if e.get("text"):
                lines.append("公式: " + e["text"].strip().replace("\n", " "))
        return "\n".join(lines) or f"（{kp_title} 无讲解素材）"

    def feedback(self, q: dict, submitted: str, correct: bool) -> str:
        tag = "对" if correct else "错"
        return f"你答「{submitted}」，{tag}。标准答案：{q.get('answer','')}"


@dataclass
class CliTeacher:
    """真模型后端。M2 启用。

    cmd 是一个把 prompt 从 stdin 喂进去、从 stdout 出结果的命令，例如：
        ["claude", "-p"]
        ["codex", "exec", "--json"]
    """
    cmd: list[str]
    timeout: int = 120
    model_name: str = ""

    def _call(self, prompt: str) -> str:
        try:
            p = subprocess.run(self.cmd, input=prompt, capture_output=True,
                               text=True, timeout=self.timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"[llm_error] {e}"
        if p.returncode != 0:
            return f"[llm_error] rc={p.returncode} {p.stderr[:200]}"
        return p.stdout.strip()

    def explain(self, kp_title: str, material: dict) -> str:
        ctx = {
            "title": kp_title,
            "lesson_blocks": [b.get("text") for b in material["lesson_blocks"] if b.get("text")],
            "equations": [e.get("text") for e in material["equations"] if e.get("text")],
        }
        prompt = (
            "你是爱尔兰中学物理老师。用下面素材给一个学生讲这个知识点，"
            "不要编造素材之外的事实，中文讲解，80-150 字。\n"
            "只输出讲解正文。\n\n" + json.dumps(ctx, ensure_ascii=False, indent=2)
        )
        return self._call(prompt)

    def feedback(self, q: dict, submitted: str, correct: bool) -> str:
        prompt = (
            "学生答了一道物理题。请用一句话指出他这一步对还是错，错在哪，"
            "不要直接给完整解题过程。\n\n"
            f"题目：{q.get('question','')}\n标准答案：{q.get('answer','')}\n"
            f"学生答案：{submitted}\n判定：{'正确' if correct else '错误'}\n"
        )
        return self._call(prompt)


class LLMJudge:
    """text / symbolic 题走不了规则判分时用。M1 不调用（直接标 needs_llm）。"""

    def __init__(self, teacher: CliTeacher):
        self.teacher = teacher

    def __call__(self, q: dict, submitted: str) -> dict:
        prompt = (
            "判断学生答案是否与标准答案等价。只输出 JSON："
            '{"verdict":"correct"|"incorrect","detail":"一句话理由"}\n\n'
            f"题目：{q.get('question','')}\n标准答案：{q.get('answer','')}\n"
            f"学生答案：{submitted}\n"
        )
        raw = self.teacher._call(prompt)
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return {"verdict": "needs_llm", "detail": "judge_parse_failed"}
