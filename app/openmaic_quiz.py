"""Version-bound Quiz preview. No grading, teaching state or shared course writes."""
from copy import deepcopy
from uuid import uuid4
import json
import re

QUESTIONS = [
    {"id": "heat-single-v1", "type": "single", "question": "固定电阻和通电时间，电流加倍，电热变为原来的几倍？",
     "options": [{"value": "A", "label": "两倍"}, {"value": "B", "label": "四倍"}]},
    {"id": "heat-multiple-v1", "type": "multiple", "question": "比较电流变化对电热的影响时，哪些量需要保持不变？",
     "options": [{"value": "A", "label": "电阻"}, {"value": "B", "label": "通电时间"},
                 {"value": "C", "label": "电流"}]},
    {"id": "heat-blanks-v1", "type": "short_answer", "question": "2 A 电流通过 4 Ω 电阻 10 s。写出电热公式、结果和国际单位符号，并说明能否直接推断温升。"},
]
BLANKS = [
    {"blankId": "formula", "order": 0, "inputType": "expression", "prompt": "电热公式"},
    {"blankId": "heat", "order": 1, "inputType": "numeric", "prompt": "电热数值"},
    {"blankId": "unit", "order": 2, "inputType": "unit", "prompt": "国际单位符号"},
    {"blankId": "reason", "order": 3, "inputType": "text", "prompt": "温升判断及理由"},
]


def validate_answers(question, blanks, answers, *, draft=False):
    """Validate the ordered wire format without rewriting the student's input."""
    if type(answers) is not list:
        raise ValueError("invalid_answers")
    if question["type"] in ("single", "multiple"):
        choices = [item["value"] for item in question["options"]]
        if (not draft and not answers or question["type"] == "single" and len(answers) > 1
                or answers != [key for key in choices if key in answers]):
            raise ValueError("invalid_choices")
        return
    if question["type"] != "short_answer" or not blanks or len(answers) != len(blanks):
        raise ValueError("invalid_blanks")
    seen = set()
    for order, (spec, item) in enumerate(zip(blanks, answers)):
        if (type(item) is not dict or set(item) != {"blankId", "order", "inputType", "value"}
                or type(item["order"]) is not int or item["order"] != order
                or any(item[key] != spec[key] for key in ("blankId", "order", "inputType"))
                or item["blankId"] in seen):
            raise ValueError("invalid_blank")
        seen.add(item["blankId"])
        value = item["value"]
        if type(value) is not str or len(value) > 512 or (not draft and not value.strip()):
            raise ValueError("invalid_value")
        if not draft:
            if spec["inputType"] == "numeric" and not re.fullmatch(
                    r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?", value.strip()):
                raise ValueError("invalid_number")
            if "units" in spec and value.strip() not in spec["units"]:
                raise ValueError("invalid_unit")


class QuizPreview:
    """A private preview attempt. Caller must authenticate the owner independently."""

    def __init__(self, owner, course, scene, version):
        self.owner = owner
        self.binding = dict(courseId=course, sceneId=scene, courseVersion=version,
                            lessonSessionId=str(uuid4()), attemptId=str(uuid4()))
        self.sequence = 0
        self.submission = None
        self.answers = {}
        self.audit = []

    def event(self, owner, body):
        if owner != self.owner:
            raise PermissionError("quiz_owner")
        if type(body) is not dict or any(body.get(k) != self.binding[k] for k in ("courseId", "sceneId")):
            raise ValueError("quiz_binding")
        kind = body.get("kind")
        if kind == "load":
            if set(body) != {"kind", "courseId", "sceneId"}:
                raise ValueError("invalid_load")
        else:
            if (kind not in ("draft", "submit") or set(body) != {*self.binding, "kind", "seq", "items"}
                    or any(body[k] != v for k, v in self.binding.items()) or type(body["seq"]) is not int):
                raise ValueError("quiz_contract")
            if self.submission is not None:
                if json.dumps(body, sort_keys=True) != self.submission:
                    raise ValueError("quiz_closed")
            else:
                if body["seq"] != self.sequence + 1:
                    raise ValueError("quiz_sequence")
                self.answers = self._decode(body["items"], kind == "draft")
                self.sequence += 1
                self.audit.append(dict(source="quiz", kind=kind, seq=self.sequence))
                if kind == "submit":
                    self.submission = json.dumps(body, sort_keys=True)
        return dict(binding=self.binding.copy(), seq=self.sequence, answers=deepcopy(self.answers),
                    feedback="已保存练习回答，不计入成绩。" if self.submission else None)

    @staticmethod
    def _decode(items, draft):
        if type(items) is not list or len(items) != len(QUESTIONS):
            raise ValueError("quiz_incomplete")
        native = {}
        for question, item in zip(QUESTIONS, items):
            qid = question["id"]
            if (type(item) is not dict or set(item) != {"questionVersionId", "type", "answers"}
                    or item["questionVersionId"] != qid or item["type"] != question["type"]):
                raise ValueError("quiz_version")
            answers = item["answers"]
            validate_answers(question, BLANKS, answers, draft=draft)
            if item["type"] == "short_answer":
                native[qid] = json.dumps([a["value"] for a in answers], ensure_ascii=False)
            elif answers:
                native[qid] = answers[0] if item["type"] == "single" else answers.copy()
        return native


if __name__ == "__main__":
    print(json.dumps({"questions": QUESTIONS, "blanks": BLANKS}, ensure_ascii=False))
