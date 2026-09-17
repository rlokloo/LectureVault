# Stage 8.1 Audit

Baseline: Stage 8.0 / package 0.14.0 / SQLite schema v9.

Stage 8.1 scope: Canonical Evidence Locator + exact excerpt/span validation.

Implemented:

- package version 0.14.1; SQLite remains schema v9 (no migration)
- immutable Canonical JSON SHA-256 verification against DB provenance
- embedded Canonical text SHA-256 verification
- sibling Canonical TXT byte/hash/content verification
- exact segment reconstruction using the Stage 7 one-newline join contract
- whole-Canonical half-open `[start, end)` character coordinates
- deterministic segment-local character coordinates
- exact excerpt equality validation
- source chunk start/end stored only as an evidence envelope
- exact search with ambiguity rejection and explicit 1-based occurrence selection
- repository revalidation immediately before Canonical evidence insertion
- extraction-run creation now verifies that the supplied Canonical text hash is actually present in the frozen artifact
- read helpers for frozen Canonical versions, Stage 8 extraction runs, and atomic claims

Not implemented in Stage 8.1:

- LLM atomic-claim extraction
- automatic concept grouping
- extraction structured artifact/finalization
- automatic overlap duplicate detection
- automatic ambiguity-to-claim semantic dependency mapping
- real L01 Stage 8 execution

Assistant-container validation before packaging:

- Stage 8.0 + Stage 8.1 focused tests: 15 passed
- full suite: 286 passed, 1 skipped
- skipped: `tests/test_recorder_gui.py` because PySide6 is unavailable in the Linux container

The user's Windows/Python 3.11 environment remains authoritative for the final local acceptance run.
