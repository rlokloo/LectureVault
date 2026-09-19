# Apply Stage 10.2 — Independent Semantic Verification

Baseline expected before applying: Stage 10.1, LectureVault 0.16.0, SQLite schema v12.

This overlay keeps schema v12 and adds the concept-scoped semantic verifier. It does **not** modify Stage 8 claims or Stage 9 draft content, and it does **not** require a database migration.

## Apply

Copy the contents of the Stage 10.2 overlay directory into the LectureVault repository root, preserving paths.

Then in Git Bash:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest tests/test_stage101_verification_foundation.py tests/test_stage102_semantic_verification.py -q
pytest -ra
```

No `lecturevault init` is required because the SQLite schema remains v12.

## First production verification

After tests pass, verify the completed Stage 9 note by pinning its note run:

```bash
lecturevault verify-note \
  --lecture-id TSDA-2026F-20260910-L01 \
  --note-run-pk noterun_de16f9f6e81d470facab125439a1a7c2
```

The first run performs concept-scoped OpenAI calls. A second identical invocation should reuse the completed verification artifacts with `provider_call_count=0` and `reused=true`.
