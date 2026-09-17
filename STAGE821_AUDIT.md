# Stage 8.2.1 Audit — Evidence Copy / Reuse Reporting Hardening

## Trigger

The first L01 production Stage 8.2 run completed with 101 stored claims and 2 conservatively rejected candidates. Both rejects were semantically supported by the Canonical Transcript but the provider normalized the requested verbatim excerpt (`we are` → `we're`; dropping leading `So ` / changing boundary capitalization). The strict Stage 8.1 locator correctly refused both non-exact excerpts. A second identical extraction reused the immutable artifact without HTTP calls, but CLI reporting repeated the source artifact's original `provider_call_count=8`, which was semantically misleading for the reused invocation.

## Changes

- package `0.14.3`; schema remains v9;
- prompt version `stage821-atomic-claims-v2`;
- extractor version `stage821-atomic-claim-extractor-v1`;
- evidence prompt/schema now require an exact character-for-character contiguous Canonical substring and state the executable membership invariant `evidence_excerpt in CANONICAL_TRANSCRIPT_SEGMENT`;
- explicit negative examples prohibit contraction, leading-word, capitalization, punctuation, spacing and wording normalization;
- deterministic locator remains strict; no fuzzy matching or automatic evidence repair was added;
- reused `ClaimExtractionReport` now reports current-invocation cache/provider/token/cost counters as zero;
- source artifact build counters are retained separately as `source_cache_hit_count`, `source_provider_call_count`, `source_input_tokens`, `source_output_tokens`, and `source_estimated_cost_usd`;
- CLI prints the `source_*` counters only for reused runs.

## Preservation

- existing L01 Stage 8.2 run/artifact is not modified;
- RAW/Canonical transcripts and resource bindings are not modified;
- Stage 8 claim artifact schema and SQLite schema remain unchanged;
- `EXTRACTED` still means grounded extraction, not factual verification.

## Verification in assistant environment

- focused `tests/test_stage82_atomic_claim_extraction.py`: 4 passed;
- full suite: 290 passed, 1 skipped;
- skip: PySide6 unavailable in the Linux verification environment.

The user's pre-Stage-8.2.1 Windows baseline is 293 passed with no skips. The test count is unchanged; Stage 8.2 assertions were strengthened to cover the new prompt and accounting semantics.
