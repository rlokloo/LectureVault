# Apply Stage 8.3.1 — Concept Class & Granularity Hardening

Baseline: Stage 8.3 / package 0.14.4 / SQLite schema v10.

This overlay advances the package to **0.14.5** while keeping SQLite schema **v10**. No database migration is required. Existing Stage 8.3 concept-grouping runs/artifacts are preserved. The new grouper contract/prompt/version produces a new immutable grouping run for the same atomic-claim run.

## Apply

Copy the overlay contents into the LectureVault repository root, then run from Git Bash:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest tests/test_stage83_concept_grouping.py tests/test_stage831_concept_grouping_hardening.py -q
pytest -ra
```

Do **not** run `lecturevault init`; schema remains v10.

## Production regrouping

After tests pass, reuse the existing grounded atomic-claim run explicitly:

```bash
lecturevault group-concepts \
  --lecture-id TSDA-2026F-20260910-L01 \
  --claim-run-pk claimrun_bf529ab97e454f3e8545c723ccbc6d0a
```

Expected behavior: a new grouping run is created because the contract/grouper/prompt identity changed. The previous Stage 8.3 grouping artifact remains untouched. Repeating the same Stage 8.3.1 command should reuse the new artifact with zero new provider calls/tokens/cost.
