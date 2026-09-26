# Stage 13.3.2 Hotfix 1 Audit

## Trigger

Live relation query produced a valid structured plan with `relation_types=["USED_FOR"]` and provenance/endpoint operations, but omitted `EXPAND_GRAPH`. The executor therefore persisted an empty relation provenance step (`relation_pks=[]`) and no endpoint expansion even though the final answer could still be generated from direct section claims.

## Root cause

`validate_structured_plan()` required `max_graph_hops > 0` for graph operations but did not enforce the dependency that relation provenance and endpoint evidence require a preceding graph expansion.

## Fix

Canonicalize structured relation plans before validation:
- relation subquestions, non-empty relation types, `FETCH_RELATION_PROVENANCE`, or `FETCH_ENDPOINT_EVIDENCE` imply graph traversal;
- if `EXPAND_GRAPH` is absent, insert it before provenance/endpoint retrieval;
- retain the existing requirement that graph retrieval uses `max_graph_hops > 0`;
- no widening of lecture scope or graph-run lineage is introduced.

## Regression coverage

Added a test whose planner intentionally omits `EXPAND_GRAPH` while requesting relation provenance and endpoint evidence. The persisted plan must include `EXPAND_GRAPH`, the executor must traverse the pinned graph run, and relation provenance must contain evidence-backed edges.

Focused validation after the fix:
- Stage 13.3.2 tests: 5 passed, 0 skipped, 0 failed, 0 errors.
- Stage 13.2 + 13.3.1 + 13.3.2 focused validation: 22 passed, 0 skipped, 0 failed, 0 errors.

Version/schema unchanged: LectureVault 0.26.0 / schema v21.
