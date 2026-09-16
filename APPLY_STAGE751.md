# Apply Stage 7.5.1 — Canonical Transcript Compatibility Migration

Stage 7.5.1 is a terminology/product-contract migration over the already-passed Stage 7.5 implementation. It does **not** roll back, delete, rename, copy, or rewrite existing Stage 7.5 `golden_*` artifacts.

## What changes

- package version: `0.12.7`
- DB schema remains `7`
- new product/API term: **Canonical Transcript**
- new producer for future changed snapshots: `stage751-canonical-v1`
- new artifact schema: `stage751-canonical-artifact-v1`
- new commands:
  - `lecturevault materialize-canonical-transcript`
  - `lecturevault list-canonical-transcripts`
- legacy commands remain compatibility aliases:
  - `materialize-golden-transcript`
  - `list-golden-transcripts`
- existing Stage 7.5 `golden_vNNNN` artifacts are recognized as `LEGACY_GOLDEN_EQUIVALENT` when their frozen RAW + resolution snapshot exactly matches the requested Canonical state.
- new snapshots are written under `data/transcripts/canonical/<lecture_id>/canonical_vNNNN/`.
- the schema-v7 tables with `golden_*` names remain internal legacy storage names only.

## Product contract

Canonical Transcript is the routine automated transcript used downstream. It does not require full-lecture human transcription.

`Canonical = immutable RAW + AUTO_RESOLVED + MANUALLY_ACCEPTED`

`REVIEW_REQUIRED`, `UNRESOLVED`, and `MANUALLY_REJECTED` preserve RAW.

`Gold Reference Transcript` is reserved for optional Stage 7.6 human-verified benchmark data and is not required for normal LectureVault operation.

## Git Bash apply

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
unzip -o LectureVault_stage751_canonical_compatibility_overlay.zip
python -m pip install -e ".[dev]"
```

## Regression

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
python - <<'PY'
from lecturevault.db.schema import SCHEMA_VERSION
print("SCHEMA_VERSION =", SCHEMA_VERSION)
PY
```

Expected on the user's Windows environment:

```text
0.12.7
237 passed
SCHEMA_VERSION = 7
```

## Existing L01 migration acceptance

The user already materialized Stage 7.5 version 1 for `TSDA-2026F-20260910-L01`. Do **not** delete it.

```bash
lecturevault materialize-canonical-transcript \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage751_canonical_$(date +%Y%m%d_%H%M%S).json"
```

For the unchanged L01 snapshot, expected key behavior is:

```text
version_number=1
producer_version=stage75-golden-v1
artifact_schema=stage75-golden-artifact-v1
artifact_kind=LEGACY_GOLDEN_EQUIVALENT
reused=true
legacy_source=true
canonical_equivalent=true
gold_reference=false
```

The artifact path should still point to the existing immutable `golden_v0001` files. No `canonical_v0001` duplicate should be created.

Then list:

```bash
lecturevault list-canonical-transcripts \
  --lecture-id TSDA-2026F-20260910-L01
```

Expected current state:

```text
canonical_version_count=1
kind=LEGACY_GOLDEN_EQUIVALENT
legacy_source=true
canonical_equivalent=true
```

If a later accepted-resolution state changes, the next materialization should allocate the next shared version number and create a native `canonical_vNNNN` artifact without touching the existing legacy artifact.
