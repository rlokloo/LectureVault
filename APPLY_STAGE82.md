# Apply Stage 8.2 — Grounded Atomic Claim Extraction

Baseline required:

- Stage 8.1 / package 0.14.1
- SQLite schema v9
- Windows Python 3.11 / Git Bash
- full Stage 8.1 regression passing

This overlay upgrades the package to 0.14.2. **There is no SQLite migration; schema remains v9.**

## 1. Apply the overlay

Copy the contents of `LectureVault_stage82_atomic_claim_extraction_overlay/` over the LectureVault repository root. Do not replace `.env`, production data, audio, transcripts, resource snapshots or the vault.

## 2. Reinstall and run regression tests

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest -ra
```

On the user's same Windows baseline, Stage 8.1 had 289 passing tests. Stage 8.2 adds four acceptance tests, so 293 passing tests are expected if the environment is otherwise unchanged.

Do not run production claim extraction until the regression suite passes.

## 3. Production command after test acceptance

For the current L01 TA Lab fixture, pin Canonical v2 and explicit speaker attribution:

```bash
lecturevault extract-claims \
  --lecture-id TSDA-2026F-20260910-L01 \
  --canonical-pk golden_8658bcd6fe9649daa1bb21a4874c2050 \
  --speaker-role TA \
  --speaker-label "Lab TA"
```

This is the first paid Stage 8.2 provider execution. It does not modify RAW or Canonical transcripts and does not rerun STT. It writes Stage 8 claim/cache artifacts and normalized claim rows only.

Before running this production command, inspect the regression result and then proceed as a separate acceptance step.
