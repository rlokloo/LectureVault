# Apply Stage 7.6.1 — Evaluation Error Alignment

## Scope

This overlay upgrades LectureVault 0.12.8 to 0.12.9 without a database migration. It adds read-only benchmark error alignment and taxonomy.

## Apply in Git Bash

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
unzip -o LectureVault_stage761_error_alignment_overlay.zip
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version: `0.12.9`. Schema remains `8`.

## L01 acceptance

```bash
lecturevault benchmark-show-errors \
  --lecture-id TSDA-2026F-20260910-L01 \
  --sample-id L01-C0004 \
  --audit-json "logs/stage761_c0004_$(date +%Y%m%d_%H%M%S).json"
```

For the current L01 state, Stage 7.6 reported two RAW word errors and Canonical == RAW. Therefore the expected high-level Stage 7.6.1 counts are:

```text
raw_error_count=2
canonical_error_count=2
fixed_error_count=0
remaining_error_count=2
introduced_error_count=0
```

The exact aligned token pairs must come from the user's human-verified Gold Reference and must not be pre-assumed by the code or documentation.
