# Stage 8.2 Hotfix 1 — Windows Canonical fixture newline parity

## Scope

Test-only hotfix for Stage 8.2. Production extraction/integrity code is unchanged.

## Root cause

The Stage 8.2 synthetic Canonical fixture wrote `canonical_transcript.txt` using
`Path.write_text()`. On Windows, text-mode newline translation can turn `\n`
into `\r\n`, while the fixture's embedded `text_sha256` was computed from the
canonical UTF-8 bytes containing `\n`.

The production Canonical writer uses binary mode and writes
`view.text.encode("utf-8")` exactly. Stage 8.1 intentionally validates the text
artifact byte-for-byte, so weakening the integrity check would be incorrect.

## Fix

Write the synthetic Canonical text artifact with:

```python
(root / "canonical_transcript.txt").write_bytes(whole.encode("utf-8"))
```

This makes the test fixture match production artifact semantics on every OS.

## Versioning

- Package remains `0.14.2`.
- SQLite schema remains `v9`.
- No database migration.
- No production data changes.

## Verification

Run:

```bash
pytest tests/test_stage82_atomic_claim_extraction.py -q
pytest -ra
```
