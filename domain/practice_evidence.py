"""Practice evidence projection and descriptive support labels."""

from typing import Any, Iterable

from domain.enums import Verdict


def first_attempt_projection(rows: Iterable[dict[str, Any]]) -> tuple[int, int, int, float]:
    """Input is chronological, scoped to one student, KP and cycle, first practice attempts."""
    graded = {}
    for index, row in enumerate(rows):
        verdict = row.get("verdict")
        if verdict in (Verdict.CORRECT, Verdict.INCORRECT, Verdict.PARTIAL):
            # A pending earlier submission can be resolved after the item was served again.
            graded.setdefault(row.get("item_version_id", ("legacy", index)), verdict)
    correct = sum(v == Verdict.CORRECT for v in graded.values())
    n = len(graded)
    return correct, n - correct, n, (1 + correct) / (2 + n) if n else 0.0


def practice_support(
    attempt: int, cycle: int, hint_level: object, *, asked: bool | None, previously_answered: bool
) -> str:
    if attempt > 1 or cycle > 0 or previously_answered:
        return "repeat"
    if type(hint_level) is not int or hint_level < 0:
        return "unknown"
    if hint_level > 0:
        return "hint"
    if asked is None:
        return "unknown"
    return "question" if asked else "independent"
