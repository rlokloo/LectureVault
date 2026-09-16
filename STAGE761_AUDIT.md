# Stage 7.6.1 Audit — Error Alignment / Taxonomy

## Purpose

Turn aggregate WER/CER into inspectable token-level errors without expanding automatic correction authority.

## Implemented

- deterministic reference-to-hypothesis token alignment;
- standard `SUBSTITUTION` / `INSERTION` / `DELETION` edit names;
- exact source token character offsets and local context;
- human-labeled `TECHNICAL_TERM` taxonomy;
- conservative `CODE_IDENTIFIER_LIKE`, `NUMBER`, and `GENERAL_TEXT` diagnostic taxonomy;
- independent RAW and Canonical error lists;
- reference-anchored multiset comparison for fixed / remaining / introduced errors;
- `benchmark-show-errors` CLI with optional immutable-style NEW audit JSON export;
- no schema migration; schema stays v8;
- no network/API call;
- package version 0.12.9.

## Local verification performed

- Python syntax compilation passed for changed runtime files.
- Pure Stage 7.6.1 metric tests: 10 passed.
- Synthetic repository/materializer integration: AUTO correction changed RAW error count 2 -> Canonical 0 and fixed count 2.
- Synthetic code-identifier case: `AAPL` reference vs `ADL` hypothesis classified `CODE_IDENTIFIER_LIKE`; RAW and Canonical each retained one error when no resolution was applied.

A full Windows project regression remains authoritative because this workspace does not contain the user's entire pre-Stage-6 source tree. The overlay adds 14 pytest cases to the current 249-test Windows baseline, so 263 passed is expected if no platform-specific difference is introduced.
