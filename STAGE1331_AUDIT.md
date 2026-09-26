# Stage 13.3.1 Audit — Query Plan Foundation

## Baseline

- Stage 13.2 accepted baseline: LectureVault 0.24.0 / schema v20.
- Stage 13.2 overlay was reconstructed on top of the uploaded Stage 13.1 source archive before this patch was applied.
- Stage 13.2 focused regression before implementation: 16 passed, 0 skipped, 0 failed, 0 errors.

## Added behavior

- schema v21 additive planning/audit tables;
- immutable validated plan and ordered subquestion snapshots;
- deterministic zero-provider planning for simple/no-evidence requests;
- strict structured planner for complex requests using only supplied seed-anchor IDs and allowed retrieval/relation vocabularies;
- planner failures persisted as FAILED Q&A runs rather than abstentions;
- exact-request early reuse before planner calls;
- cloned plan/subquestion snapshots on reused history rows;
- `show-qa-run` plan/subquestion reconstruction;
- Stage 13.2 evidence selector and answer grounding path remain authoritative.

## Focused verification

```text
LectureVault test summary: 21 passed, 0 skipped, 0 failed, 0 errors
```

This covers Stage 13.1 retrieval, Stage 13.2 grounded Q&A, and the five Stage 13.3.1 planning tests.

## Full regression in diagnostic Linux environment

All 76 test files were executed in bounded batches to avoid command timeouts.

```text
LectureVault diagnostic aggregate: 423 passed, 4 skipped, 0 failed, 0 errors
```

The four skips are environment/GUI-related in the Linux diagnostic environment. The accepted Windows Stage 13.2 baseline was 424 passed / 0 skipped, and Stage 13.3.1 adds five tests, so the Windows/Python 3.11 acceptance target is:

```text
LectureVault test summary: 429 passed, 0 skipped, 0 failed, 0 errors
```

## Deferred by contract

Stage 13.3.1 does not execute multi-hop graph expansion and does not perform cross-lecture variation classification. The v21 tables for those later audit records are created but remain unused until Stage 13.3.2/13.3.3.
