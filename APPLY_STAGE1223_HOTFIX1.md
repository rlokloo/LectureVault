# Apply Stage 12.2.3 Hotfix 1

This hotfix changes only the Stage 12.2.3 read-only regression test.

Reason: SQLite WAL/checkpoint bookkeeping can change the raw bytes of the main `.sqlite3` file after a read connection, even when no logical rows are modified. The previous test compared the database file SHA-256 and could therefore fail on Windows despite a logically read-only Preview.

The test now compares a SHA-256 fingerprint of SQLite's logical SQL dump, while keeping the existing registry-state assertions.

No package version or schema change is required. After overlaying the files, rerun the Stage 12.2.3 focused suite before continuing production Preview acceptance.
