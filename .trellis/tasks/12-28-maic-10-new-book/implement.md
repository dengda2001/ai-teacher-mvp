# MAIC-10 Implementation Plan

1. Register the authoritative 49-file HTML manifest and mark the 19 `did-not-check` files preview-only.
2. Parse deterministic structure and source anchors; emit counts, omissions, and diffs for all required content classes.
3. Add source/parser-version cache keys and immutable revision outputs.
4. Enforce that only reviewed revisions can publish and that published revisions are protected.
5. Capture command output and redacted manifests as acceptance evidence; block and retain the prior revision on failure.
