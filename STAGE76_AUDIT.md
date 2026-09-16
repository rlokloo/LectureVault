# Stage 7.6 Audit — Evaluation Benchmark Foundation

## Scope

- Selected segment benchmark registry; no full-lecture manual transcript requirement.
- Explicit human Gold Reference versioning separate from Canonical Transcript.
- Deterministic WER/CER and technical-term metrics.
- Stage 7 technical detection/candidate/AUTO/correction safety metrics.
- Immutable, content-addressed evaluation reports.
- Additive SQLite schema v8.

## Contracts

1. RAW transcript and existing Canonical artifacts are never mutated by evaluation.
2. Exported reference templates are not Gold Reference.
3. Gold Reference registration requires explicit `--human-verified` confirmation.
4. Gold Reference is scoped to a selected RAW segment and pins its RAW snapshot hash.
5. Any RAW benchmark snapshot mismatch fails hard.
6. Canonical Transcript is explicitly `gold_reference=false`; Gold Reference is separately `human_verified_reference=true`.
7. Technical-term benchmark labels come from the human reference registration, not silently from Stage 7 predictions.
8. Identical Gold Reference versions and identical evaluation runs are reused.
9. Existing Stage 7.5/7.5.1 tables/artifacts remain untouched.

## Local verification

- Stage 7.6 focused tests: 12 passed.
- Full Linux regression: 246 passed / 1 skipped (PySide6 unavailable in verification environment).
- Schema: v8.
- Package: 0.12.8.

## Metrics v1

- RAW / Canonical: WER, CER.
- Technical terms: reference/hypothesis/matched occurrences, recall, precision, error rate.
- Stage 7 detector: precision, recall against human-reference technical error events.
- Candidates: Top-1 and Top-3 recall.
- AUTO: precision and unsupported auto-resolution rate.
- Canonical correction: coverage and erroneous-correction rate.
- Improvement: RAW minus Canonical WER/CER and technical-term recall delta.

Metrics with no applicable denominator are emitted as `null` / `NA` rather than being fabricated as perfect scores, except safety rates with zero attempted unsafe actions, which are `0.0`.
