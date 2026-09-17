# Apply Stage 8.2.1 — Evidence Copy / Reuse Reporting Hardening

This incremental overlay applies on top of the current Stage 8.2 + Windows fixture hotfix baseline.

## Version

- package: `0.14.3`
- SQLite schema: `v9` (unchanged; **do not run a migration for this patch**)
- claim prompt: `stage821-atomic-claims-v2`
- extractor: `stage821-atomic-claim-extractor-v1`

## Apply

Copy the contents of the overlay directory into the LectureVault repository root, preserving paths. Then run in Git Bash:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest tests/test_stage82_atomic_claim_extraction.py -q
pytest -ra
```

`lecturevault init` is not required because schema remains v9.

## Production consequence

The prompt fingerprint changed deliberately. Re-running `extract-claims` for the same Canonical input after this patch creates a new extraction identity and therefore makes fresh provider calls once. The prior Stage 8.2 claim artifact remains immutable and reusable under its old identity. Subsequent identical Stage 8.2.1 runs should reuse the new artifact with `provider_call_count=0` and `source_provider_call_count` showing the original build calls.
