# Apply Stage 8.0 Foundation

This incremental overlay upgrades LectureVault from the Stage 7 baseline (`0.13.0`, schema v8) to the Stage 8.0 foundation (`0.14.0`, schema v9).

It is additive: the pre-existing generic `claims` and `claim_evidence` tables are preserved. Stage 8 writes to new normalized tables.

## Apply

From the project root in Git Bash, copy the patch contents over the repository root, then run:

```bash
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest -ra
```

Initialize/migrate the production database only after the temporary test suite succeeds:

```bash
lecturevault init
```

`lecturevault init` creates the Stage 8.0 tables if absent and advances `schema_meta.schema_version` to `9`. It does not delete the legacy claim tables or existing transcript/resource data.

## What this patch adds

- `STAGE8_CONTRACT.md`
- `lecturevault.knowledge.claims` enums/contracts
- schema v9 Stage 8 normalized claim tables
- repository provenance guards for extraction runs, claims, evidence, ambiguity dependencies and overlap relations
- Stage 8.0 acceptance tests

## Not implemented yet

This patch does not yet run LLM claim extraction or materialize a Stage 8 claim artifact. It also does not claim exact excerpt-to-Canonical slice validation. Those are the next Stage 8.1/8.2 steps.
