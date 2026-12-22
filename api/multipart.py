"""Validate one submission against the public prompt, before consuming an attempt."""
from llm.numeric_input import parse_quantity
from .errors import invalid_input


def validate_parts(spec: dict, answers: object) -> dict:
    inputs = {part["id"]: part["input"] for part in spec["parts"]}
    if not isinstance(answers, dict) or not answers:
        raise invalid_input("请至少回答一个小问。", field="parts")
    for key, answer in answers.items():
        inp = inputs.get(key)
        if not inp or not isinstance(answer, dict) or answer.get("kind") != inp["kind"]:
            raise invalid_input("小问或答案类型不匹配。", field=key)
        kind = inp["kind"]
        if kind == "numeric":
            values = answer.get("values")
            fields = {f["key"]: f.get("unit", "") for f in inp["fields"]}
            if (set(answer) != {"kind", "values"} or not isinstance(values, dict)
                    or values.keys() != fields.keys()
                    or any(not isinstance(values[k], str) or parse_quantity(values[k], u) is None
                           for k, u in fields.items())):
                raise invalid_input("请检查本问的数值、算式和单位。", field=key)
        elif kind == "short_text":
            text = answer.get("text")
            if (set(answer) != {"kind", "text"} or not isinstance(text, str)
                    or not text.strip() or len(text) > inp["max_length"]):
                raise invalid_input("请填写有效文字或留空跳过此问。", field=key)
        elif kind == "choice":
            selected = answer.get("selected")
            valid = {o["id"] for o in inp["options"]}
            if (set(answer) != {"kind", "selected"} or not isinstance(selected, list)
                    or not selected or not all(isinstance(v, str) and v in valid for v in selected)
                    or len(set(selected)) != len(selected)
                    or (not inp.get("multiple") and len(selected) != 1)):
                raise invalid_input("请检查所选选项。", field=key)
        else:
            raise invalid_input("暂不支持此题型。", field=key)
    return answers
