# Stage 12.2.3 Hotfix 1 Audit

## Problem

`test_stage1223_projection_conflict_detection_is_read_only` compared the raw bytes of the SQLite main database file before and after a side-effect-free Preview call. On Windows, the file hash changed even though the concept publication registry remained `ACTIVE` and no logical mutation occurred.

## Root cause

LectureVault uses SQLite WAL mode. Opening/closing read connections can trigger WAL/checkpoint bookkeeping that changes the main database file bytes independently of logical row content. Therefore raw file SHA-256 is not a reliable unit-test oracle for logical read-only behavior in a freshly-mutated temporary WAL database.

## Fix

- Added a logical SQLite fingerprint based on `sqlite3.Connection.iterdump()`.
- Replaced raw DB-file SHA assertions in Stage 12.2.3 Preview side-effect tests with the logical DB fingerprint.
- Preserved explicit registry-state and publication/artifact count assertions.
- No production source behavior changed.

## Validation

Assistant environment:
- `tests/test_stage1223_publication_preview.py`: 7 passed, 1 skipped (PySide6 unavailable).
- publication-focused regression: 27 passed, 1 skipped.

Final authority remains the user's Windows/Python 3.11 environment.
