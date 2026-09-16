# Stage 7.2.2 Audit — PRIMARY-Aware Precision Hardening

## Trigger

After `TimeSeries-Week2_Practice.ipynb` was bound as a third PRIMARY resource for L01, Stage 6 semantic routing improved but the richer HIGH/MEDIUM candidate universe exposed five deterministic false positives in Stage 7.2.1.

The notebook also established a crucial distinction: some raw lecture words can be valid and directly PRIMARY-grounded while still being intentionally rejected by the Stage 6 STT keyword quality gate. `depression` in the PHQ-9 example is the reference case.

## Changes

- package version: `0.12.5`;
- SQLite schema: unchanged at v7;
- detector: `stage722-detector-v3`;
- candidate generator: `stage722-candidates-v3`;
- collect PRIMARY-attested canonical surfaces before STT keyword quality admission;
- use PRIMARY-attested surfaces only as raw-reading protection, not as candidate admission;
- block same-length fuzzy substitutions when the would-be replaced raw token is itself PRIMARY-attested;
- block morphology-only replacement of a protected technical surface embedded in surrounding prose;
- require a strong single-token corruption for equal-length multi-token correction candidates;
- suppress truncated spans when adding one boundary token completes a known protected multi-token phrase;
- include protected and PRIMARY-attested surfaces in the candidate-universe fingerprint;
- expose `primary_attested_surface_count` in the audit/CLI output.

## Integrity

Stage 7.2.2 still:

- does not call STT;
- does not call an LLM;
- may read an exact Stage 6 semantic cache only;
- never mutates RAW transcript;
- never creates a resolution;
- never promotes PRIMARY-attested quality-rejected terms into STT keyword emission;
- preserves prior detector rows as history by using a new detector version.

## Real-L01 regression cases encoded in tests

Must not detect:

```text
just residual
residual just
time series is depression
multiplicative, it means
multiplicative time
```

Must continue to detect the synthetic strong-corruption controls:

```text
prediction internal -> prediction interval
order correlation -> autocorrelation
MSC -> MSE
```

## Local verification

Full reconstructed Stage 7.4 baseline plus Stage 7.2.2 changes:

```text
213 passed
1 skipped
0 failed
```

The skip is the existing Linux PySide6 GUI skip. Windows is expected to execute the GUI test, so the expected Windows total is 216 passed.
