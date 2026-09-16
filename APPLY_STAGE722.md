# Apply Stage 7.2.2 — PRIMARY-Aware Precision Hardening

Stage 7.2.2 hardens deterministic ambiguity detection after real L01 testing with `TimeSeries-Week2_Practice.ipynb` bound as a third PRIMARY resource.

## Apply

From the LectureVault project root in Git Bash:

```bash
unzip -o LectureVault_stage722_precision_hardening_overlay.zip
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version:

```text
0.12.5
```

SQLite schema remains:

```text
SCHEMA_VERSION = 7
```

## Re-run current lecture detection

The Stage 6.2.3 semantic cache created after binding the Lab notebook is reused without another LLM call:

```bash
lecturevault detect-ambiguities \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage722_lab_ipynb_$(date +%Y%m%d_%H%M%S).json"
```

Expected header includes:

```text
detector_version=stage722-detector-v3
generator_version=stage722-candidates-v3:...
semantic_cache_used=true
primary_attested_surface_count=...
```

For the current L01 + three PRIMARY resources, the five Stage 7.2.1 false positives found in the previous run should no longer be emitted:

- `just residual -> Residuals`
- `time series is depression -> Time Series Regression`
- `residual just -> Residuals`
- `multiplicative, it means -> Multiplicative Model`
- `multiplicative time -> Multiplicative Model`

Do not delete historical Stage 7.2/7.2.1 ambiguity rows. The new detector version isolates the current run while preserving audit history.
