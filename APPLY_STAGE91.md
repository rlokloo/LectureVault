# Apply Stage 9.1 — Deterministic Bilingual Note Foundation

Baseline before this patch:

- package `0.14.5`
- SQLite schema `v10`
- Stage 8.3.1 complete

After applying:

- package `0.15.0`
- SQLite schema `v11`

This patch is additive. It does not invoke an LLM and does not generate production lecture notes yet.

## 1. Install and test first

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest tests/test_stage91_note_foundation.py -q
pytest -ra
```

Do not run `lecturevault init` until tests pass.

## 2. Back up the production SQLite database

Close Recorder/GUI processes first.

```bash
STAMP=$(date +%Y%m%d_%H%M%S)
BACKUP="backups/stage91_pre_v11_${STAMP}/lecturevault.sqlite3"
mkdir -p "$(dirname "$BACKUP")"
python -c "import sqlite3,sys; src=sqlite3.connect('data/lecturevault.sqlite3'); dst=sqlite3.connect(sys.argv[1]); src.backup(dst); dst.close(); src.close(); print('backup=', sys.argv[1])" "$BACKUP"
python -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); print('backup_schema_version=', c.execute(\"SELECT value FROM schema_meta WHERE key='schema_version'\").fetchone()[0]); print('backup_integrity_check=', c.execute('PRAGMA integrity_check').fetchone()[0]); c.close()" "$BACKUP"
```

Expected pre-migration version: `10`; integrity: `ok`.

## 3. Additive migration

```bash
lecturevault init
```

Then verify schema v11 and the six new note tables. No Stage 9.1 production generation command is required; Stage 9.2 will add the synthesis workflow.
