# Apply Stage 10.2.1 — Semantic Policy Hardening

Baseline: Stage 10.2 / LectureVault 0.16.1 / SQLite schema v12.

This overlay upgrades the package to 0.16.2 while keeping schema v12 unchanged.

## Apply

Copy the contents of the Stage 10.2.1 overlay directory into the LectureVault repository root, preserving paths.

Then in Git Bash:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest tests/test_stage101_verification_foundation.py tests/test_stage102_semantic_verification.py tests/test_stage1021_semantic_policy_hardening.py -q
pytest -ra
```

No `lecturevault init` migration is required because SQLite remains schema v12.

## Re-run production verification

The hardened prompt/contract/verifier/cache identities intentionally invalidate Stage 10.2 semantic reuse. Keep the prior completed verification run immutable and run the same command again:

```bash
lecturevault verify-note \
  --lecture-id TSDA-2026F-20260910-L01 \
  --note-run-pk noterun_de16f9f6e81d470facab125439a1a7c2
```

A new `verification_run_pk` should be created. Existing Stage 10.2 verification rows/artifacts are not overwritten.
