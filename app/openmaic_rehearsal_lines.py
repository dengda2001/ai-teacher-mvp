"""Exact-match editorial changes for local previews, never the approved export."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

LINES = Path(__file__).resolve().parents[1] / "content/openmaic_boards/rehearsal_lines.json"


def edit_lines(context):
    changes = json.loads(LINES.read_text(encoding="utf-8"))
    script = deepcopy(context)
    revisions = []
    for i, unit in enumerate(script["teacher_script"]):
        original = sha256(unit["text"].encode()).hexdigest()
        if original in changes:
            unit["text"] = changes[original]
            revisions.append(dict(original_index=i, original_sha256=original,
                                  revised_sha256=sha256(unit["text"].encode()).hexdigest()))
    return script, revisions
