# Apply Stage 7.3 — Semantic Resolver + Precision-First AUTO Gate

Stage 7.3 resolves only ambiguities produced by the current Stage 7.2.1 detector.
It does not rerun STT and never mutates the RAW transcript.

## Apply

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
unzip -o LectureVault_stage73_semantic_resolver_overlay.zip
python -m pip install -e ".[dev]"
```

Expected package version:

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
# 0.12.3
```

Schema remains v7:

```bash
python - <<'PY'
from lecturevault.db.schema import SCHEMA_VERSION
print("SCHEMA_VERSION =", SCHEMA_VERSION)
PY
# SCHEMA_VERSION = 7
```

Run tests:

```bash
pytest -ra
```

## Resolve one lecture

This command can make one paid semantic API call for all current ambiguities in the lecture.
Repeated identical runs reuse the local content-addressed cache.

```bash
lecturevault resolve-ambiguities \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage73_resolutions_$(date +%Y%m%d_%H%M%S).json"
```

Do not use `--force` for routine reruns. `--force` bypasses the Stage 7.3 semantic cache and calls the provider again.

## AUTO_RESOLVED gate

The LLM cannot auto-resolve by confidence alone. AUTO_RESOLVED requires all of:

- LLM judgment = `SUPPORTED_CORRECTION`;
- LLM current-lecture support = `STRONG`;
- confidence >= 0.985;
- Stage 7.2.1 candidate is already auto-eligible;
- selected candidate is rank 1;
- detection score >= 0.95;
- lexical score >= 0.84;
- final candidate score >= 0.95;
- exact PRIMARY evidence is present;
- competing-candidate final-score margin >= 0.08 when a competitor exists;
- candidate is verified, never `LLM_UNVERIFIED`.

Failure of any automatic gate produces `REVIEW_REQUIRED`, not an automatic correction.
`NO_SAFE_RESOLUTION` produces `UNRESOLVED` and preserves RAW text.

## Unverified suggestions

The model may optionally record a specific alternative term when no supplied verified candidate fits.
Such a term is persisted as `LLM_UNVERIFIED` with `eligible_for_auto_resolution=false`.
It is audit/review information only.
