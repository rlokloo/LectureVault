# Stage 11.2.2 Windows CRLF Hotfix Audit

## Failure cause
The candidate stored the managed-block SHA-256 from LF-generated text. On Windows, `Path.write_text()` used by user/test edits can rewrite the file with CRLF. Preflight then hashed the extracted CRLF block byte-for-byte and falsely classified it as a managed edit.

The idempotence comparison had the same LF-vs-CRLF problem and could force an unnecessary managed-block rewrite.

## Correction
`concepts.py` now canonicalizes line endings only for managed-block hash/equality operations. Full-file hashes remain byte-exact. Atomic publication writes remain byte-based. User content outside the managed block is not normalized or overwritten.

## Verification in assistant environment
Applied to the full 0.18.3 source snapshot plus Stage 11.2.2 candidate:
- focused Stage 11/11.2/11.2.1/11.2.2: 24 passed
- full suite collected: 369 tests
- full suite executed in 3 batches: all passed

Final acceptance still requires the user's Windows/Python 3.11 run and production LectureVaultTest2 projection.
