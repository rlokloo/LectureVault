# Stage 9.2 Audit

Implemented grounded multilingual bilingual note synthesis over the Stage 9.1 deterministic foundation.

## Implemented

- package `0.15.1`, schema remains v11;
- one independent synthesis unit per concept group;
- OpenAI Responses API structured output with `gpt-5.6-terra` default and medium reasoning;
- English summary synthesis from grounded atomic claims only;
- Korean summary aligned to the exact same supporting claims;
- explicit Korean/mixed-source policy that checks Korean output against original source claims rather than relying on back-translation;
- complete `USED_IN_SUMMARY / SUPPORTING_ONLY / REDUNDANT` coverage contract;
- academic-only Korean AI enrichment in Stage 9.2 v1;
- per-concept content-addressed cache;
- one default deterministic-repair attempt for malformed provider output;
- validated provider results are all collected before any note section rows are persisted;
- aggregate model-run/cost accounting;
- deterministic Stage 9.1 materialization and completed-run artifact verification/reuse;
- CLI: `lecturevault generate-note`.

## Synthetic acceptance coverage

Stage 9.2 tests cover:

- English-only source concept;
- Korean-only source concept grounding both EN and KO units;
- mixed EN/KO source concept with identical supporting claim sets;
- invalid/cross-concept claim support rejection;
- coverage mismatch rejection;
- AI-enrichment rejection for lab concepts;
- one repair call followed by per-concept cache reuse;
- provider failure before persistence leaves no partial note section/summary/coverage/enrichment rows;
- completed note-run reuse performs no backend calls;
- overlapping source chunk ranges remain independently rendered through Stage 9.1 materialization.

## Validation performed in assistant environment

- `pytest tests/test_stage91_note_foundation.py tests/test_stage92_note_synthesis.py -q` -> 14 passed.
- full regression -> 313 passed, 1 skipped.
- skipped module: existing PySide6 GUI test unavailable in the Linux validation environment.

Windows/Python 3.11 and real provider production validation remain to be run by the user after patch application.
