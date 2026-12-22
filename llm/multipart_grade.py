"""Score configured parts in order, batching only written answers for judgment."""
import json

from domain.enums import Verdict
from domain.multipart import parse_spec
from runtime.teaching.contracts import GradeResult

from .gateway import LLMGateway
from .mixed_grade import combine, grade_written
from .numeric_grade import grade_numeric


def grade_multipart(item: dict, submitted: str, *, gateway: LLMGateway | None = None,
                    trace_id: str | None = None) -> GradeResult:
    try:
        parts = parse_spec(item.get("answer_spec"))["parts"]
    except ValueError:
        return GradeResult(int(Verdict.NEEDS_JUDGE), None, "小问配置有误，待复核")
    try:
        answers = json.loads(submitted)
    except ValueError:
        answers = {}
    if not isinstance(answers, dict):
        answers = {}

    marks = {}
    written = []
    texts = {}
    for part in parts:
        key = part["id"]
        spec = part["input"]
        answer = answers.get(key)
        marks[key] = (0.0, "未作答")
        if not isinstance(answer, dict) or answer.get("kind") != spec["kind"]:
            continue
        if spec["kind"] == "short_text":
            written.append({**spec, "key": key, "label": part["label"]})
            texts[key] = answer.get("text")
        elif spec["kind"] == "choice":
            selected = answer.get("selected")
            if isinstance(selected, list) and selected and all(isinstance(v, str) for v in selected):
                correct = sorted(selected) == sorted(spec["correct"])
                marks[key] = (float(correct), "选择正确" if correct else "选择有误")
        elif spec["kind"] == "numeric":
            values = answer.get("values")
            if isinstance(values, dict) and any(str(v).strip() for v in values.values() if v is not None):
                result = grade_numeric({"answer_spec": {"fields": spec["fields"]}}, json.dumps(values))
                marks[key] = (result.score, result.detail)

    marks.update(grade_written(item, written, texts, gateway, trace_id))
    return combine([(p["id"], p["label"], p["marks"]) for p in parts], marks)
