# Stage 10.3 Audit — Verification Resolution & Targeted Re-verification

## Contract

- package: `0.17.0`
- SQLite schema: `v13`
- resolution contract: `stage103-verification-resolution-v1`
- planner: `stage103-safe-resolution-planner-v1`
- resolved note overlay: `stage103-resolution-note-overlay-v1`
- targeted verification contract: `stage103-targeted-reverification-v1`

## Invariants

1. Stage 8 atomic claims, Stage 9 note rows, and prior Stage 10 verification runs are immutable.
2. Resolution decisions are durable and versioned in separate v13 tables.
3. AI-only failures may auto-plan/apply `OMIT_AI_ENRICHMENT`; lecture-derived semantic changes never silently auto-apply.
4. Resource conflicts default to `KEEP_HOLD`; `ACCEPT_RESOURCE_CONFLICT` requires an explicit human action.
5. Summary/claim/support corrections are represented as immutable overrides and materialized into a new completed note revision.
6. Unchanged concepts perform zero provider calls during targeted re-verification.
7. Changed concepts alone are rebuilt and independently verified under the Stage 10.2.2 verifier.
8. Accepting a resource conflict suppresses only that resource blocker. It cannot suppress unrelated claim/summary/translation blockers in the same section.
9. `READY_WITH_WARNINGS` is a Stage 10.3 final-resolution state; it preserves accepted conflicts as warnings rather than erasing them.

## Acceptance coverage

Synthetic tests cover:

- additive v12→v13 resolution tables;
- safe blocker classification;
- AI omission auto-application;
- explicit human acceptance of a PRIMARY-resource conflict;
- zero-call reuse when no concept content changes;
- one-concept-only re-verification after one summary override;
- source Stage 9 immutability and creation of a distinct resolved note run;
- final warning status that does not release unrelated blockers.
