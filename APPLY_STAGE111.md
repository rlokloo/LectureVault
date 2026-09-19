# Apply Stage 11.1 — Target-Scoped Publication Versioning

1. Copy this overlay into the LectureVault repository root.
2. Activate the Python 3.11 virtual environment.
3. Run `pip install -e ".[dev]"`.
4. Run Stage 11 focused tests and the full regression suite.
5. Back up the production SQLite database before migrating schema v14 → v15.
6. Run `lecturevault init`. The migration transactionally rebuilds only `published_notes`, preserves existing rows/output paths, and removes the legacy lecture-global version uniqueness constraint.
7. Validate that schema v15 is active and `PRAGMA integrity_check` is `ok`.
8. Use a fresh test Vault to verify target-scoped v001, same-target reuse, and user-edit protection.

Expected publication policy:

- Vault A first publish → `<lecture_id>.md` (v001)
- Vault B first publish → `<lecture_id>.md` (v001)
- Same target + same source + intact file → reuse, no write
- Same target + user-edited prior file → new `__v002.md`, prior file untouched
- Historical Stage 11 rows are never renumbered or renamed by the migration
