"""Keep practice history distinct across successive remedial lessons."""

MAX_CYCLES = 2  # Two replans after the initial explanation.
ROUND_SIZE = MAX_CYCLES + 1


def next_round(cycle: int) -> int:
    return (cycle // ROUND_SIZE + 1) * ROUND_SIZE
