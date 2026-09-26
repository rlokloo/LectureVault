# Stage 13.3.2 Hotfix 2 — Deterministic Relation Intent + Executor-Gated Relation Citations

Baseline: LectureVault 0.26.0 / schema v21 / Stage 13.3.2 Hotfix 1 applied.

## Purpose

Fix the remaining live-path gap where a relation-style question could be classified as deterministic `EVIDENCE_LOOKUP`, skip graph expansion, yet still cite relations that were present in the Stage 13.1 seed bundle.

## Changes

1. Deterministic planner recognizes relation intent such as `관계`, `관련`, `용도`, `사용`, `used for`, `use to`, `purpose`.
2. Deterministic relation plans execute:
   - `FETCH_SECTION_EVIDENCE`
   - `EXPAND_GRAPH`
   - `FETCH_RELATION_PROVENANCE`
   - `FETCH_ENDPOINT_EVIDENCE`
3. Specific relation types are inferred conservatively from question wording; otherwise only relation types already exposed by seed anchors are used.
4. Relation citations are now eligible only when the Stage 13.3.2 executor has provenance-validated the relation PK. Seed relations are never citation-eligible merely because search returned them.
5. Adds live-pattern regression coverage.

No schema migration. Version remains 0.26.0 and schema remains v21.
