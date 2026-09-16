# Apply Stage 7.2.1 — Precision Hotfix

This overlay updates LectureVault from **0.12.1** to **0.12.2**.
SQLite schema remains **v7**.

Stage 7.2.1 is a precision hardening pass for the deterministic technical-term
ambiguity detector. It does not call STT or an LLM and it does not modify RAW
transcript rows.

## What changed

- Stage 6.2.3 semantic cache is reused **read-only** when an exact current transcript/PRIMARY/candidate request cache is available. Only HIGH/MEDIUM canonical terms (and their validated
  aliases) enter the preferred candidate universe.
- If no matching semantic cache exists, candidate admission falls back to the
  stricter intersection: deterministic lecture route **AND** exact PRIMARY
  resource-version support.
- PRIMARY support is evidence; it is no longer sufficient by itself to admit a
  candidate when a semantic cache is present.
- Acronym edits require an uppercase acronym-shaped RAW token. Ordinary words
  such as `Yes`, `use`, `test`, and `add` cannot be rewritten to DES/MSE/TES/ADF.
- Known technical acronyms such as MAE are protected from neighboring-acronym
  edit-distance rewrites.
- Generic phrase expansion is blocked (`the time series -> Stock Time Series`,
  `prediction -> Prediction error`, etc.).
- Morphology/grammar variants are excluded from transcript correction
  (`predicting -> Prediction`, `decompose it -> decomposition`, plural changes,
  `mean squared error -> Mean Square Error`).
- Exact technical subspans are protected unless the full phrase contains one
  strong same-position corruption, allowing cases such as
  `time series is depression -> Time Series Regression`.
- Candidate `eligible_for_auto_resolution` is no longer granted merely because
  a deterministic candidate exists. It requires a matching semantic HIGH/MEDIUM
  cache decision and strong lexical evidence. Final AUTO_RESOLVED remains a
  later Stage 7.3 decision.

## Apply

From Git Bash at the LectureVault project root:

```bash
unzip -o LectureVault_stage721_precision_hotfix_overlay.zip
python -m pip install -e ".[dev]"
```

Verify:

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version:

```text
0.12.2
```

The database schema remains:

```bash
python - <<'PY'
from lecturevault.db.schema import SCHEMA_VERSION
print("SCHEMA_VERSION =", SCHEMA_VERSION)
PY
```

Expected:

```text
SCHEMA_VERSION = 7
```

## Real L01 acceptance rerun

No API call is expected. Stage 7.2.1 reuses an already-existing Stage 6.2.3
semantic cache only when the exact current transcript, PRIMARY bindings, build,
and candidate request match; otherwise it uses the conservative deterministic fallback.

```bash
lecturevault detect-ambiguities \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage721_ambiguities_$(date +%Y%m%d_%H%M%S).json"
```

Check these header fields:

```text
detector_version=stage721-detector-v2
generator_version=stage721-candidates-v2:...
admission_policy=SEMANTIC_CACHE_HIGH_MEDIUM
semantic_cache_used=true
```

For the existing L01 baseline, a matching Stage 6.2.3 cache should normally be
available. If `semantic_cache_used=false`, do not treat that alone as a runtime
failure; inspect why the cache no longer matches before moving to Stage 7.3.

Stage 7.2.1 acceptance requires a large reduction from the Stage 7.2 false
positive set while retaining plausible real corruptions such as
`time series is depression -> Time Series Regression`.
