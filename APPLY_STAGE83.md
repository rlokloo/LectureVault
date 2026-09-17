# Apply Stage 8.3 — Concept Grouping Hardening

Baseline: Stage 8.2.1 / package 0.14.3 / SQLite schema v9.

This overlay advances package to **0.14.4** and SQLite schema to **v10**. The migration is additive: existing atomic claims/evidence and prior Stage 8 artifacts are preserved.

## Apply and test

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest -ra
```

After tests pass, back up the production SQLite database with the SQLite backup API as in Stage 8.0, then run:

```bash
lecturevault init
```

Verify `schema_meta.schema_version=10` and the three new tables: `concept_grouping_runs`, `concept_groups`, `concept_group_memberships`.

## Production command

Pin the completed Stage 8.2.1 claim run explicitly:

```bash
lecturevault group-concepts \
  --lecture-id TSDA-2026F-20260910-L01 \
  --claim-run-pk CLAIM_RUN_PK
```

The command performs one content-addressed grouping provider call unless an identical grouping artifact already exists. It never modifies the pinned atomic claims or their evidence.
