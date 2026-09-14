# Stage 6.1.1 v2 Audit

## Purpose

This iteration addresses the residual quality issues found in the real TSDA routing audit after
Stage 6.1.1 v1. It intentionally does **not** replace the tokenizer.

## Changes

### 1. Instruction / sentence-fragment rejection

The STT quality gate now rejects phrase candidates beginning with high-confidence prose or
assignment leaders such as `both`, `compute`, `write`, `create`, `perform`, `make`,
`implement`, `calculate`, `return`, and `plot`.

This directly targets examples such as:

- `both point forecast`
- `make both point forecast`
- `compute descriptive statistics`

The broad lexicon can still retain these candidates for audit; they are filtered from STT hints.

### 2. Evidence-aware phrase subsumption

Routing now detects contiguous shorter/longer phrase pairs only when:

- both candidates passed the quality gate;
- both have the exact same RESOURCE_BLOCK support set; and
- both have the same corpus occurrence count.

This is deliberately stricter than substring matching. A shorter term with any independent
source evidence is retained.

Examples covered by regression tests:

- `Variable Models` is suppressed when it is only the suffix of `Binary Variable Models` in
  exactly the same source blocks.
- `Time series forecasting` / `Time series forecasting models` do not consume two hint slots
  when their evidence is identical; the stronger routed surface is retained.
- `Least Squares` is **not** suppressed when it has independent evidence outside
  `Least Squares Estimation`.
- If the transcript/query exactly matches the shorter phrase, that stronger context priority is
  respected and phrase dedup does not overrule it.

Audit rows remain visible and use `status=DEDUPLICATED` plus
`dedup_reason=same_evidence_subphrase`.

### 3. Sparse PDF acronym-definition recovery

Normal blank lines remain hard boundaries. A fallback is used only for PDF-like local text with
at least two repeated blank-wrap gaps. Common bullet glyphs and punctuation remain hard
boundaries, and only the last eight non-empty lines are considered.

This recovers layouts like:

```text
○

Double

Exponential

Smoothing

(DES)
○
```

as `Double Exponential Smoothing -> DES`, and similarly for TES, without accepting the existing
negative regression case `Double Exponential\n\nSmoothing (DES)`.

## Cache / reproducibility

The extractor, acronym, and quality policy versions were bumped. They are included in the
lexicon fingerprint, so the first real build after applying this patch must not silently reuse the
Stage 6.1.1 v1 build. No prior build/artifact is deleted.

## Verification performed here

Environment used for assistant-side automated verification:

- Linux
- Python 3.13.5 (outside the project's declared production range)
- PySide6 unavailable

Result after applying the overlay to a clean copy of the supplied source + Stage 6.1.1 v2 hotfix
baseline:

- 133 passed
- 1 skipped (`tests/test_recorder_gui.py`, PySide6 unavailable)
- 0 failed

The user previously obtained 123 passed / 0 failed on Windows Python 3.11. This patch adds 11
regression cases. Windows/Python 3.11 remains the release-authoritative runtime validation.
