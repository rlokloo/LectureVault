# Stage 7.2.1 Audit — Precision Hotfix

## Scope

Stage 7.2.1 hardens Stage 7.2 after the real L01 audit exposed severe
false-positive behavior despite the synthetic test suite passing.

The previous L01 run contained examples such as:

- `Yes -> DES/TES`
- `use -> MSE`
- `test -> TES`
- `the time series -> Stock Time Series`
- `probably be -> Probability`
- `same thing -> Smoothing`
- morphology-only changes such as `predicting -> Prediction`

Those patterns are incompatible with the Stage 7 precision-first contract.

## Invariants retained

- RAW transcript is immutable.
- No re-STT.
- No LLM/API call in Stage 7.2.1.
- Candidate text still originates only from Stage 6 lexicon terms, exact PRIMARY
  resource evidence, or validated aliases.
- `LLM_UNVERIFIED` is not generated here.
- Stage 7.2.1 creates detector/candidate/evidence rows only; it does not create an
  AUTO_RESOLVED decision.
- SQLite schema remains v7.

## New precision gates

1. **Cache-only semantic admission**
   - matching Stage 6.2.3 cache only;
   - HIGH/MEDIUM canonical targets admitted;
   - no provider call is possible from this path.

2. **Deterministic fallback admission**
   - lecture-routed AND exact PRIMARY-version support;
   - all candidates are non-auto-eligible without semantic cache support.

3. **Acronym shape gate**
   - RAW must itself be uppercase acronym-shaped;
   - known domain acronyms are protected from neighbor rewrites.

4. **Protected technical subspan gate**
   - normal technical phrases embedded in a larger span cannot be expanded into a
     different concept merely by fuzzy similarity;
   - one strong same-position corruption remains allowed.

5. **No generic concept expansion**
   - candidate content-token count cannot exceed RAW content-token count.

6. **Morphology/grammar exclusion**
   - derivational or plural changes are not treated as STT corruption.

7. **Auto-eligibility separation**
   - semantic HIGH/MEDIUM cache admission + lexical score >= 0.84 required;
   - Stage 7.3 still performs the final resolution decision.

## Regression calibration

The test suite explicitly covers:

- ordinary words vs acronym aliases;
- MAE protection;
- generic phrase expansion protection;
- morphology-only protection;
- semantic cache HIGH/MEDIUM admission;
- PRIMARY-only LOW exclusion;
- deterministic fallback non-auto eligibility;
- semantic cache invalidation after PRIMARY binding changes;
- preserved true-positive-style cases:
  - `time series is depression -> Time Series Regression`
  - `prediction internal -> prediction interval`
  - `order correlation -> autocorrelation`
  - `MSC -> MSE`

`order correlation -> autocorrelation` is intentionally retained for review but
is not Stage 7.2.1 auto-eligible because its lexical score is below the stricter
auto-eligibility threshold.

## Assistant environment verification

Fresh Linux regression target for this patch:

```text
179 passed
1 skipped (PySide6 unavailable in assistant Linux environment)
0 failed
```

The corresponding Windows count is expected to be 182 passed because the three
GUI tests skipped in Linux run on the user's Windows environment.

Real L01 acceptance remains authoritative and must be rerun on the user's local
LectureVault database before Stage 7.2.1 is marked PASS.
