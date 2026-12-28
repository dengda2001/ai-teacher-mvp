# MAIC-12 Implementation Plan

1. Ingest approved MAIC-10 question sources with stable source hashes.
2. Preserve original question/answer/explanation and emit exact, fuzzy, conflict, and unlinked association results.
3. Route uncertain associations to teacher review; enforce teacher/student isolation.
4. Validate formal grading and mastery through LangGraph, never an external boolean or AI replacement.
5. Capture association, isolation, and formal-route evidence; rollback on any source or route mismatch.
