"""Descriptive evidence only. Passing criteria are evaluated separately."""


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
