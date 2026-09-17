# Stage 8.2 Audit — Grounded Atomic Claim Extraction

## Scope

Stage 8.2 implements the first end-to-end atomic claim extraction layer on top of Stage 8.0/8.1 without changing SQLite schema v9.

## Implemented

- package version 0.14.2;
- `ClaimExtractionConfig` and explicit `claim_extraction` app configuration;
- `OpenAIAtomicClaimExtractor` using Responses API Structured Outputs;
- per-segment content-addressed provider cache;
- prompt and output-schema SHA-256 fingerprints;
- bounded lexical retrieval of exact-version PRIMARY resource blocks;
- LLM output restricted to claim/category/verbatim excerpt/language/concept/resource refs;
- no model-provided offsets or timestamps;
- deterministic Stage 8.1 exact excerpt location before DB insertion;
- rejection audit for unlocatable transcript excerpts, including resource-only attempted claims;
- exact PRIMARY `resource_pk/version_pk/block_pk` context persistence;
- ambiguity snapshot in extraction identity;
- automatic `UNCERTAIN` + `MEANING_CRITICAL` dependency when unresolved raw text occurs in exact claim evidence;
- deterministic overlap duplicate relations using exact normalized evidence/claim text plus overlapping chunk envelopes;
- aggregate `model_runs` / cost-usage audit and immutable `atomic_claims.json` artifact;
- completed-run artifact reuse without new provider calls;
- finalization gate requiring Canonical `CLAIM_SUPPORT` for every stored claim.

## Not implemented / deliberately deferred

- Stage 10 factual support/contradiction verification;
- fuzzy or semantic claim deduplication;
- automatic speaker identity/diarization;
- COURSE_CONTEXT injection into the Stage 8.2 v1 model prompt;
- precise word/sentence timestamps;
- broad numeric/negation/formula-specific risk detectors;
- automatic resume of a partially written PREPARED claim run;
- Stage 9 bilingual note generation.

## Acceptance tests

`tests/test_stage82_atomic_claim_extraction.py` verifies:

1. a PRIMARY-only statement cannot become a lecture claim without exact Canonical evidence;
2. transcript evidence is located deterministically and PRIMARY citations stay contextual;
3. an unresolved ambiguity inside exact evidence makes the claim UNCERTAIN and stores the dependency;
4. exact duplicate claims/evidence across overlapping chunk envelopes are linked with `OVERLAP_DUPLICATE_OF`;
5. exact completed extraction identity reuses the artifact without provider calls;
6. the provider output JSON schema contains no trusted offsets/timestamps;
7. the per-segment provider cache is content-addressed and reusable.

## Local verification in the assistant environment

- Stage 8.0 + 8.1 + 8.2 focused suite: 19 passed.
- Full suite: 290 passed, 1 skipped.
- Skip reason: PySide6 unavailable in the Linux verification environment (`tests/test_recorder_gui.py`).
- Windows GUI/COM and production OpenAI provider execution were not run in this environment.

The user's Windows Stage 8.1 baseline was 289 passed with no skips. With the four new Stage 8.2 tests, 293 passes are expected on the unchanged Windows environment.

## Hotfix 1 — Windows synthetic Canonical newline parity

User Windows validation exposed a test-fixture-only mismatch: the Stage 8.2
fixture used `Path.write_text()` for `canonical_transcript.txt`, which can
translate LF to CRLF on Windows even though its embedded SHA-256 was computed
from LF UTF-8 bytes. Production Canonical materialization already writes exact
UTF-8 bytes in binary mode. The fixture now uses `write_bytes(...)`; Stage 8.1
byte-level integrity validation remains unchanged.
