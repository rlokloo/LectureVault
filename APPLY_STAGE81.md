# Apply Stage 8.1 Canonical Evidence Locator

This incremental overlay upgrades LectureVault from Stage 8.0 (`0.14.0`, SQLite schema v9) to Stage 8.1 (`0.14.1`, SQLite schema v9).

**There is no database migration in this patch.** The production DB already migrated to schema v9 at Stage 8.0 and should remain v9.

## Apply

From the project root in Git Bash, copy this patch's contents over the repository root, then run:

```bash
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest -ra
```

Do **not** run `lecturevault init` merely for Stage 8.1; no schema change is required.

## What this patch adds

- `src/lecturevault/knowledge/evidence.py`
- exact immutable Canonical artifact/text integrity checks
- exact excerpt/span and segment-coordinate locator
- repository-side evidence revalidation before insert
- Stage 8.1 acceptance tests
- Stage 8 contract/audit updates

## Expected DB state

```text
schema_version=9
```

Stage 8.1 should not create production claim rows by itself. Real L01 extraction is a later step after the locator layer is locally accepted.
