# Apply Stage 10.1 — Independent Verification Foundation

Baseline expected before applying: Stage 9 pass, LectureVault 0.15.1, SQLite schema v11.

This overlay adds schema v12 and the deterministic Stage 10 verification/publication-gate foundation. It does **not** call an LLM verifier and does **not** modify completed Stage 8/9 artifacts.

## Apply

Copy the contents of the Stage 10.1 overlay directory into the LectureVault repository root, preserving paths.

Then in Git Bash:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest tests/test_stage101_verification_foundation.py -q
pytest -ra
```

## Production DB migration

Only after tests pass, close Recorder/GUI processes and confirm the current DB is healthy. Create a SQLite online backup, verify the backup, then run:

```bash
lecturevault init
```

Expected schema after migration: `12`.

New tables:

- `verification_runs`
- `verification_results`
- `verification_evidence`
- `publication_gates`
- `publication_gate_blockers`

They should initially contain zero rows because Stage 10.1 has no production verifier CLI.
