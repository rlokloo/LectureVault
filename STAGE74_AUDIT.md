# Stage 7.4 Audit — Human Review + Resolved Transcript Overlay

## Scope

Stage 7.4 implements:

- current-detector human review queue;
- append-only `MANUALLY_ACCEPTED` / `MANUALLY_REJECTED` decisions;
- optional human override of prior `AUTO_RESOLVED` decisions;
- candidate-based or explicit human-verified acceptance text;
- deterministic resolved transcript view over immutable RAW;
- RAW-preserving metadata for unresolved/rejected spans;
- RAW and resolution snapshot hashes for Stage 7.5 lineage.

It does **not** create a Golden Transcript artifact and does not call STT, audio, Vision, or LLM APIs.

## Core invariants

1. RAW transcript rows are never modified.
2. Human decisions append new resolution rows; prior LLM/AUTO/HUMAN history is retained.
3. Repeating an identical human decision is idempotent and reuses the current resolution row.
4. Manual review is restricted to the configured current detector version.
5. `MANUALLY_ACCEPTED` is applied to resolved view.
6. `MANUALLY_REJECTED`, `REVIEW_REQUIRED`, and `UNRESOLVED` preserve RAW text.
7. A later human reject can supersede an earlier AUTO_RESOLVED decision in the current view without deleting the AUTO history.
8. Stale detector ambiguities do not enter the current resolved view.
9. Applied overlays must match their exact RAW character spans and may not overlap.
10. The resolved view freezes deterministic RAW/resolution snapshot hashes but does not persist a Golden artifact yet.

## Local verification

Fresh reconstructed Stage 7.3 baseline plus Stage 7.4 changes:

```text
209 passed
1 skipped
0 failed
```

The skip is the existing Linux PySide6 GUI skip. Windows is expected to execute those GUI tests.

## Stage 7.4-specific coverage

- candidate-based manual acceptance;
- custom human-verified acceptance text;
- accept idempotency;
- changed human decision append-only history;
- manual reject after manual accept;
- manual reject overriding AUTO_RESOLVED;
- default review queue filtering;
- optional AUTO/manual queue inclusion;
- stale detector review rejection;
- stale detector exclusion from current view;
- unresolved RAW preservation + ambiguity metadata;
- candidate/text mismatch rejection;
- acceptance input validation;
- stable RAW hash + changed resolution hash;
- reject idempotency;
- explicit human acceptance of `LLM_UNVERIFIED` candidates only after human verification;
- no-resolution ambiguity RAW preservation;
- Stage 7.4 CLI registration.
