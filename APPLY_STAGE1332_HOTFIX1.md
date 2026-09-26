# Apply Stage 13.3.2 Hotfix 1

Baseline: LectureVault 0.26.0 / schema v21 / Stage 13.3.2 overlay applied.

Purpose: enforce the graph traversal invariant at the planner/executor boundary. A structured relation plan that requests relation provenance or endpoint evidence but omits `EXPAND_GRAPH` is canonicalized to include graph expansion before provenance/endpoint retrieval.

No schema migration is required. Version remains 0.26.0 and schema remains v21.

After overlaying the files, run the Stage 13.2/13.3.1/13.3.2 focused tests and then the full test suite. Expected Windows/Python 3.11 full-suite result: 434 passed, 0 skipped, 0 failed, 0 errors.
