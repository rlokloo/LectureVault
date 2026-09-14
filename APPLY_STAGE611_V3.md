# LectureVault Stage 6.1.1 v3 overlay patch

This archive is an overlay patch for an existing LectureVault 0.10.2 project.
Extract/copy the archive contents into the LectureVault project root and allow
existing files to be overwritten.

It does not contain or replace `.env`, `.venv`, `.git`, `config/`, `data/`,
lecture resources, audio, transcripts, or the production SQLite database.
There is no database schema migration.

## Changes

- package version: `0.10.3`
- extractor implementation: `stage611-v3`
- STT quality policy: `stage611-quality-v3`
- routing audit schema: `stage611-routing-audit-v3`
- normalize attached presentation prefixes such as
  `Example-Trigonometric Models` -> `Trigonometric Models`
- prefer a source-complete technical head on true same-evidence routing ties,
  while stronger transcript/query routing still wins
- generic assignment/lab phrases ending in heads such as `function` or `code`
  remain auditable but lose the filename-week boost and receive a small ranking
  penalty unless PRIMARY or exact context evidence applies

## Verify in Git Bash

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version: `0.10.3`.

The patch was regression-tested in the assistant Linux environment with
`138 passed, 1 skipped, 0 failed`; the skip was the PySide6 GUI test because
PySide6 is not installed in that environment. The user's Windows/Python 3.11
result is authoritative.
