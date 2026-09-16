# Stage 7.5.1 Audit — Canonical Transcript Compatibility Migration

## Scope

Correct the Stage 7.5 product terminology without invalidating its already-created immutable artifacts or requiring a schema migration.

## Contract

- Routine downstream transcript is **Canonical Transcript**, not human gold truth.
- Full-lecture human transcription is never required for routine Canonical generation.
- Every current `AUTO_RESOLVED` and `MANUALLY_ACCEPTED` correction remains mandatory in Canonical output.
- Review/unresolved/rejected decisions preserve RAW.
- Existing Stage 7.5 artifacts are immutable historical artifacts.
- Exact legacy Stage 7.5 snapshots are reused as canonical-equivalent rather than duplicated.
- New snapshot states use native `canonical_vNNNN/canonical_transcript.*` artifacts.
- `Gold Reference Transcript` is reserved for optional Stage 7.6 benchmark truth.
- DB schema remains v7; legacy `golden_*` table/PK names are storage compatibility details.

## Implementation

- added `lecturevault.transcript.canonical`
- `CANONICAL_PRODUCER_VERSION=stage751-canonical-v1`
- `CANONICAL_ARTIFACT_SCHEMA=stage751-canonical-artifact-v1`
- native payload explicitly records:
  - `artifact_kind=CANONICAL_TRANSCRIPT`
  - `purpose=SYSTEM_CANONICAL_TRANSCRIPT`
  - `gold_reference=false`
  - `human_verified_reference=false`
- legacy exact snapshot classification: `LEGACY_GOLDEN_EQUIVALENT`
- legacy Stage 7.5 artifact validation reuses the already-tested Stage 7.5 integrity path
- accepted-resolution completeness reuses Stage 7.5 lineage invariants
- old CLI commands delegate to Canonical materialization so future snapshots are not newly created under `golden_*` paths

## Test coverage added

11 Stage 7.5.1 tests cover:

1. schema v7 + both new/legacy CLI names;
2. exact existing Stage 7.5 snapshot reuse with zero copy/rename;
3. explicit non-gold-reference semantics for legacy-equivalent result;
4. changed snapshot after legacy v1 creates native canonical v2 while v1 bytes remain unchanged;
5. native Canonical artifact terminology/schema;
6. mandatory AUTO_RESOLVED application and lineage;
7. MANUALLY_ACCEPTED application without full human transcript requirement;
8. UNRESOLVED RAW preservation with automatic materialization;
9. native snapshot idempotent reuse;
10. native artifact tamper hard failure;
11. legacy/native version classification.

## Assistant environment result

```text
Stage 7.5.1 focused: 11 passed
Full regression: 234 passed, 1 skipped
```

The single skip is the pre-existing Linux PySide6 GUI skip. Based on the established Windows delta, expected user Windows regression is `237 passed`.

## Acceptance criterion for the user's current L01

Because the user already has a valid Stage 7.5 `golden_v0001` with the current RAW/resolution snapshot, `materialize-canonical-transcript` must reuse that exact artifact:

- same storage PK;
- version 1;
- same SHA-256;
- same artifact paths;
- no new `canonical_v0001` directory;
- `legacy_source=true`;
- `canonical_equivalent=true`;
- `gold_reference=false`.
