# Stage 8.3.1 Audit — Concept Class & Granularity Hardening

## Scope

- keep SQLite schema v10;
- advance package to 0.14.5;
- remove the Stage 8.3 ADMINISTRATIVE claim/seed hard lock;
- keep a deterministic guard for purely administrative groups;
- make `claim_category` and `concept_class` explicitly separate semantics;
- strengthen Stage-9 note-heading granularity against over-merge;
- preserve atomic claims/evidence and all prior grouping artifacts.

## Version identity

- contract: `stage831-concept-grouping-v2`;
- grouper: `stage831-concept-grouper-v2`;
- prompt: `stage831-concept-grouping-v2`;
- artifact schema: `stage831-concept-groups-v2`;
- cache schema: `stage831-concept-group-cache-v2`.

## Acceptance targets

- mixed ADMINISTRATIVE + substantive seed can belong to an ACADEMIC concept;
- purely administrative groups cannot be mislabeled ACADEMIC/LAB/OTHER;
- repository permits an administrative mention inside a semantic academic group;
- prompt explicitly protects Linear Trend / OLS / Prediction Interval boundaries and parent/child concept boundaries;
- old Stage 8.3 run identity and new Stage 8.3.1 identity can coexist;
- Stage 8.3 and full regression tests remain green.

## Test results

Validated in the assistant Linux environment after implementation:

- Stage 8.3 + 8.3.1 focused: **9 passed**;
- full regression: **299 passed, 1 skipped**;
- skip reason: PySide6 unavailable in the Linux validation environment (`tests/test_recorder_gui.py`).

The previous Windows Stage 8.3 baseline was 298 passed. Stage 8.3.1 adds four tests, so the expected unchanged Windows environment result is **302 passed**. Windows GUI/production L01 regrouping are not claimed as verified until the user runs them.
