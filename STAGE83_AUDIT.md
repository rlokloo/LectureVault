# Stage 8.3 Audit — Concept Grouping Hardening

## Scope

Implemented a versioned concept-grouping layer between grounded atomic claims and Stage 9 note generation.

## Contract

- package 0.14.4; SQLite schema v10;
- fixed classes: ACADEMIC / LAB_PROCEDURE / ADMINISTRATIVE / OTHER;
- original atomic `claim_text`, evidence, status and Stage 8.2 `concept_key` remain unchanged;
- deterministic normalized exact-key seeds are indivisible;
- LLM groups only supplied seeds and cannot add lecture facts;
- every seed and every claim must be covered exactly once;
- ADMINISTRATIVE atomic claims are hard-locked to ADMINISTRATIVE groups;
- overlap-duplicate claims must share a group;
- content-addressed cache/run identity and immutable artifact SHA reuse are enforced.

## Tests performed in the build environment

- Stage 8.3 focused: 5 passed.
- Stage 8.0–8.3 focused: 24 passed.
- Full regression: 295 passed, 1 skipped.
- The one skip is `tests/test_recorder_gui.py` because PySide6 is unavailable in the Linux build environment.
- `python -m compileall -q src tests` passed.
- CLI parser exposes `group-concepts`.

Windows/Python 3.11 GUI and production L01 grouping are not claimed as verified until run by the user.
