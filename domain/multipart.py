"""Single-level, subject-independent item specification and student projection."""
import json
import math


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) in (int, float) and abs(value) <= 1e100 and math.isfinite(value)


def _rows(rows, key="id"):
    if not isinstance(rows, list) or not rows:
        raise ValueError("列表不能为空")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not _text(row.get(key)) or not _text(row.get("label")):
            raise ValueError("缺少标识或标签")
        name = row[key]
        if name in seen or name.strip() != name or name in ("__proto__", "constructor", "prototype"):
            raise ValueError("无效或重复标识")
        seen.add(name)
    return seen


def parse_spec(raw: str | dict) -> dict:
    spec = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(spec, dict) or spec.get("type") != "multi_part":
        raise ValueError("需要 multi_part 规格")
    _rows(spec.get("parts"))
    for part in spec["parts"]:
        if not _number(part.get("marks")) or part["marks"] <= 0:
            raise ValueError("小问分值必须为正数")
        inp = part.get("input")
        if not isinstance(inp, dict):
            raise ValueError("缺少小问输入规格")
        kind = inp.get("kind")
        if kind == "numeric":
            _rows(inp.get("fields"), "key")
            for field in inp["fields"]:
                tol = field.get("tolerance", 0)
                if (not _number(field.get("value")) or not _number(tol) or tol < 0
                        or not isinstance(field.get("unit", ""), str)):
                    raise ValueError("数值、单位或容差无效")
        elif kind == "choice":
            ids = _rows(inp.get("options"))
            correct = inp.get("correct")
            if (not isinstance(correct, list) or not correct
                    or not all(_text(key) and key in ids for key in correct)
                    or len(set(correct)) != len(correct)
                    or not isinstance(inp.get("multiple", False), bool)
                    or (not inp.get("multiple") and len(correct) != 1)):
                raise ValueError("选择题答案不合法")
        elif kind == "short_text":
            if not _text(inp.get("rubric")) or ("distinct_group" in inp and not _text(inp["distinct_group"])):
                raise ValueError("缺少文字评分要求或去重组不合法")
        else:
            raise ValueError("不支持的小问题型")
    return spec


def public_spec(raw: str | dict) -> dict:
    parts = []
    for part in parse_spec(raw)["parts"]:
        inp = part["input"]
        public = {"kind": inp["kind"]}
        if inp["kind"] == "numeric":
            public["fields"] = [{k: f[k] for k in ("key", "label", "unit") if k in f}
                                for f in inp["fields"]]
        elif inp["kind"] == "choice":
            public["options"] = [{"id": o["id"], "label": o["label"]} for o in inp["options"]]
            public["multiple"] = inp.get("multiple", False)
        else:
            public["max_length"] = 1000
        parts.append(dict(id=part["id"], label=part["label"], marks=part["marks"], input=public))
    return {"kind": "multi_part", "parts": parts}
