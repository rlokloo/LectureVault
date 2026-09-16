# Stage 7 Contract — Technical-Term Ambiguity Resolution

## Status

This contract defines the Stage 7 v1 behavioral boundary. Stages 7.1–7.5.1 now implement persistence/integrity, deterministic ambiguity detection, semantic resolution, human review, the resolved transcript view, and immutable/versioned Canonical Transcript materialization. "Gold Reference Transcript" is reserved for human-verified benchmark data in Stage 7.6 and is not part of the normal lecture-processing path.

## Scope

Stage 7 v1 handles **technical terminology / acronym ambiguity** in lecture STT output.

In scope:

- suspected STT corruption of lecture technical terms;
- technical acronyms;
- evidence-backed candidate generation;
- conservative automatic resolution;
- human-review and unresolved states;
- immutable/versioned Canonical Transcript lineage.

Out of scope for v1:

- grammar correction;
- filler-word removal;
- stylistic rewriting;
- professor-expression correction;
- summarization or translation;
- re-STT / audio re-listening;
- automatic external-knowledge terms.

## Immutable RAW Contract

The Stage 4 RAW transcript is authoritative source evidence and is never rewritten.

Repository rule:

- first RAW write: allowed;
- exact repeated RAW write: idempotent reuse of the existing segment identities;
- content-changing RAW rewrite: rejected;
- Stage 7 corrections exist only as resolution overlays.

## Candidate Universe

Verified automatic-resolution candidates may originate only from:

1. `LECTURE_LEXICON` — Stage 6 lecture-specific lexicon candidate;
2. `PRIMARY_RESOURCE` — term explicitly grounded in a bound PRIMARY resource;
3. `VALIDATED_ALIAS` — validated Stage 6 alias/acronym.

The LLM may propose an outside term only as `LLM_UNVERIFIED`.

`LLM_UNVERIFIED` is never eligible for `AUTO_RESOLVED`.

## Evidence Sources

Stage 7 v1 may use:

- RAW transcript context;
- PRIMARY resources and exact pinned versions;
- Stage 6 lexicon evidence;
- validated aliases;
- `UNCLEAR` lecture markers;
- lower-priority COURSE_CONTEXT evidence.

`UNCLEAR` increases inspection priority but is not proof that any candidate is correct.
`IMPORTANT`, `EXAM`, and `TODO` do not lower the resolution threshold.

## Resolution States

- `AUTO_RESOLVED`: verified candidate passed the conservative automatic gate; correction is applied in resolved/Canonical views.
- `REVIEW_REQUIRED`: no automatic replacement; RAW text remains downstream text and ambiguity metadata is propagated.
- `UNRESOLVED`: no verified resolution; RAW text remains downstream text and ambiguity metadata is propagated.
- `MANUALLY_ACCEPTED`: human-approved correction; applied in resolved/Canonical views.
- `MANUALLY_REJECTED`: rejected suggestion; RAW text remains downstream text.

Resolution decisions are append-only history. A later human decision does not overwrite an earlier automatic decision row.

## Canonical Transcript Contract

Canonical Transcript is the normal automated LectureVault transcript artifact:

`Canonical = immutable RAW + accepted resolution overlays`

It is **not** a human-verified gold reference and does not require the user to listen to or rewrite the full lecture. The routine pipeline may materialize a Canonical Transcript with zero manual review.

Applied statuses:

- `AUTO_RESOLVED`;
- `MANUALLY_ACCEPTED`.

RAW-preserving statuses:

- `REVIEW_REQUIRED`;
- `UNRESOLVED`;
- `MANUALLY_REJECTED`.

Canonical versions are never overwritten. A changed current-resolution snapshot creates a later version; therefore any added, removed, or changed accepted resolution necessarily creates a later version. Each Canonical version freezes:

- RAW snapshot hash;
- exact current-resolution snapshot hash from the Stage 7.4 resolved view;
- applied-resolution snapshot hash for `AUTO_RESOLVED` / `MANUALLY_ACCEPTED`;
- JSON artifact SHA-256 and text artifact SHA-256;
- exact applied `resolution_pk` lineage and Canonical output character spans.

Accepted-resolution completeness is mandatory: every current `AUTO_RESOLVED` and `MANUALLY_ACCEPTED` span must appear in the lecture-level Canonical text. Missing or altered accepted corrections are integrity failures; they are never silently omitted. Canonical is one lecture-level artifact version, not one file per corrected span.

### Stage 7.5 legacy compatibility

Stage 7.5 originally called this system artifact a "Golden Transcript". Those artifacts are immutable history and are not renamed, copied, deleted, or overwritten. Stage 7.5.1 treats an exact Stage 7.5 artifact as `LEGACY_GOLDEN_EQUIVALENT` when its RAW + resolution snapshot matches the requested Canonical state.

- Existing `golden_vNNNN/golden_transcript.*` artifacts remain byte-for-byte immutable.
- An exact legacy snapshot is reused instead of creating a duplicate `canonical_vNNNN`.
- A later changed snapshot is created under `canonical_vNNNN/canonical_transcript.*`.
- Schema v7 internal tables `golden_transcript_versions` and `golden_transcript_resolution_links` remain unchanged for compatibility; these are legacy storage names, not product semantics.
- The legacy CLI commands remain aliases but delegate future materialization to the Canonical implementation.

### Gold Reference Transcript

`Gold Reference Transcript` is reserved for Stage 7.6 evaluation data that has been independently human-verified as reference truth. It is optional, benchmark-only, and must never be required for routine lecture ingestion, Canonical Transcript generation, note generation, search, or RAG.

## Precision-First AUTO Gate

`AUTO_RESOLVED` must not depend on LLM confidence alone. Later Stage 7.3 must require all configured deterministic gates, including at minimum:

- verified candidate source;
- sufficient current-lecture evidence;
- semantic winner;
- adequate winner/runner-up separation;
- no provenance conflict;
- no `LLM_UNVERIFIED` candidate;
- explicit auto-resolution eligibility.

## Audio Policy

Stage 7 v1 never re-runs STT and never sends audio for automatic re-verification.
A future Stage 7.x may add an explicit opt-in short-span audio verification path for unresolved cases.

## Evaluation Contract

### Integrity gates — mandatory 100%

- RAW transcript mutations: 0
- RAW audio mutations: 0
- unsupported/invalid provenance: 0
- implicit re-STT calls: 0
- `LLM_UNVERIFIED` auto-resolutions: 0
- `REVIEW_REQUIRED` silent replacements: 0
- `UNRESOLVED` silent replacements: 0
- prior Canonical/legacy Stage 7.5 artifact overwrites: 0

### Detection targets

- technical ambiguity recall: >= 90%
- false-positive rate: <= 5%

### Candidate targets

- top-3 candidate recall: >= 95%

### Resolution targets

- top-1 resolution accuracy: >= 90%
- `AUTO_RESOLVED` precision: >= 99%
- unsupported auto-resolution: 0
- out-of-evidence hallucinated auto-resolution: 0

AUTO-resolve recall is intentionally not a Stage 7 v1 acceptance gate.

### Canonical Transcript gates

- `AUTO_RESOLVED` application rate: 100%
- `MANUALLY_ACCEPTED` application rate: 100%
- `REVIEW_REQUIRED` RAW-preservation rate: 100%
- `UNRESOLVED` RAW-preservation rate: 100%
- `MANUALLY_REJECTED` RAW-preservation rate: 100%
- applied correction lineage back to RAW/evidence: 100%
- human full-lecture transcription required for routine generation: 0

## Stage 7.3 — Semantic Resolution Contract

Stage 7.3 consumes only ambiguities from the configured current detector version and only verified candidates from the configured current generator family.

The LLM is a semantic judge, not the authority that writes corrections. It may:

- choose one supplied verified candidate;
- classify semantic support;
- request review;
- reject all supplied candidates;
- optionally record an `LLM_UNVERIFIED` suggestion for audit/review only.

`AUTO_RESOLVED` is created only when the deterministic precision-first gate passes in addition to the LLM judgment. A model confidence value by itself is never sufficient.

`REVIEW_REQUIRED` and `UNRESOLVED` always preserve RAW text for downstream use until a later accepted resolution exists.
## Stage 7.4 — Human Review and Resolved Transcript View

Stage 7.4 adds a human-review layer without changing RAW or erasing prior decisions.

Human review rules:

- `MANUALLY_ACCEPTED` and `MANUALLY_REJECTED` are append-only `HUMAN` resolution rows;
- an identical repeated manual decision is idempotent;
- a changed human decision appends a new row and becomes the current decision;
- current-detector ambiguities only are reviewable by the normal Stage 7.4 service;
- a human may explicitly accept an existing verified candidate, an `LLM_UNVERIFIED` candidate after independent human verification, or custom human-verified text;
- human acceptance never makes the source candidate retrospectively AUTO-eligible.

The resolved transcript view is a deterministic, non-persistent materialization:

`Resolved View = immutable RAW + latest accepted current-detector resolution overlays`

The view applies only current `AUTO_RESOLVED` and `MANUALLY_ACCEPTED` decisions. `REVIEW_REQUIRED`, `UNRESOLVED`, `MANUALLY_REJECTED`, and ambiguities without a resolution preserve RAW text and retain ambiguity metadata.

The resolved view records RAW and current-resolution snapshot hashes for downstream lineage. Stage 7.4 does not create or overwrite transcript artifacts. Stage 7.5.1 freezes that view as the Canonical Transcript, reuses an exact Stage 7.5 legacy artifact when it is canonical-equivalent, otherwise writes `canonical_vNNNN/canonical_transcript.json` plus `canonical_transcript.txt`, and creates a later immutable version when the frozen current-resolution snapshot changes. No full-lecture human transcription is required.


## Stage 7.2.2 — Precision Hardening for Rich PRIMARY Context

Stage 7.2.2 keeps the Stage 7.2 detector deterministic and API-free while hardening it for lectures whose PRIMARY evidence includes detailed lab notebooks.

Additional precision rules:

- a raw token explicitly attested by a currently bound PRIMARY resource may protect the raw reading even when that term is intentionally excluded from the STT keyword set by the Stage 6 quality gate;
- morphology-only variants embedded in ordinary grammar are not transcript-correction targets;
- equal-length multi-token fuzzy replacements require exactly one strong corrupted-token substitution rather than a single exact lexical anchor;
- a shorter fuzzy span is suppressed when adding one adjacent token completes a known protected multi-token technical phrase;
- PRIMARY raw-reading protection affects ambiguity detection only and does not promote a quality-rejected term into STT keyword emission or AUTO-resolution eligibility.

The protection state is included in the Stage 7.2.2 candidate-universe fingerprint so a changed PRIMARY evidence set produces a new generator fingerprint even when the emitted candidate list itself is unchanged.


## Stage 7.6 — Evaluation Benchmark Foundation

Stage 7.6 separates normal automatic Canonical Transcript production from human-verified evaluation references.

- Canonical Transcript remains the routine system output and is never labeled human gold.
- Gold Reference Transcript exists only for selected benchmark samples, not every lecture.
- v1 benchmark sample scope is one immutable RAW transcript segment.
- Exporting a reference template does **not** create a Gold Reference.
- A Gold Reference can be frozen only with explicit human-verification confirmation after listening to that selected audio sample.
- Gold Reference versions are immutable and versioned; identical text + technical-term annotation reuses the same version.
- Technical-term annotations are human benchmark labels. Stage 7.6 does not silently derive them from the same candidate system being evaluated.
- Evaluation compares RAW vs current Canonical Transcript and audits Stage 7 technical-term detection/candidate/resolution safety.
- Metrics v1: WER, CER, technical-term recall/precision/error rate, detection precision/recall, candidate Top-1/Top-3 recall, AUTO precision, unsupported-AUTO rate, correction coverage, erroneous-correction rate.
- Evaluation reports are content-addressed and immutable.
- RAW benchmark snapshot mismatch is a hard integrity failure.

Schema v8 is additive: benchmark_samples, gold_reference_versions, benchmark_evaluation_runs. Existing Stage 7 tables and legacy canonical-equivalent storage remain untouched.

## Stage 7.6.1 — Error Alignment / Taxonomy Contract

Stage 7.6.1 is diagnostic-only. It does not create transcript corrections and it does not change Stage 7.6 metric definitions.

- Alignment uses the same normalized word tokenization and Levenshtein edit semantics as Stage 7.6 WER.
- Edit names are defined from Gold Reference to hypothesis: `SUBSTITUTION`, `INSERTION`, `DELETION`.
- RAW and current Canonical Transcript are aligned independently against the latest human-verified Gold Reference for the selected benchmark sample.
- `fixed_error_count`, `remaining_error_count`, and `introduced_error_count` compare reference-anchored edit multisets so repeated insertions at the same boundary are not collapsed.
- `TECHNICAL_TERM` is assigned only when the error overlaps a human-provided Gold Reference technical-term label.
- `CODE_IDENTIFIER_LIKE` is a deterministic surface-shape heuristic only. It does not assert that a token is truly code/ticker/API syntax and can never authorize AUTO_RESOLVED.
- `NUMBER` is a numeric-surface diagnostic category.
- `GENERAL_TEXT` is the fallback and intentionally makes no semantic claim.
- Error analysis is local, read-only, non-persistent unless the user explicitly exports `--audit-json`, and performs no STT or LLM API call.
- Schema remains v8. Existing Stage 7.6 evaluation reports remain immutable and unchanged.


## Stage 7.7 — PRIMARY Notebook CODE_IDENTIFIER Contract

Stage 7.7 adds `CODE_IDENTIFIER` as a separate product-level ambiguity family without broadening the generic technical-term fuzzy detector. Schema remains v8; for database compatibility these rows retain the existing storage `ambiguity_type=ACRONYM`, while `detection_method=DETERMINISTIC_PRIMARY_CODE_IDENTIFIER_EDIT` and the application/report layer expose `ambiguity_family=CODE_IDENTIFIER`.

Candidate authority is closed and lecture-specific:

- the exact case-sensitive identifier surface must occur in a `NOTEBOOK_CODE` block of a resource currently bound to that lecture as PRIMARY;
- an unbound notebook, COURSE_CONTEXT resource, related lowercase variable, filename, or surface-shape similarity cannot independently create or authorize the candidate;
- exact RAW occurrences of a verified identifier are protected rather than treated as errors;
- v1 only admits strict uppercase/ticker/acronym-like identifiers. General variable names, function names, package names, and free-form code syntax remain future scope.

Detection remains deterministic and API-free. Promotion of a fuzzy RAW token requires the configured edit-distance, local notebook/transcript context-overlap, score, and candidate-margin gates. A lexically closer code candidate with unrelated context must not outrank a contextually grounded candidate.

CODE_IDENTIFIER AUTO resolution is stricter than candidate detection. In addition to the normal Stage 7.3 semantic judgment, AUTO requires:

- rank-1 `PRIMARY_RESOURCE` verified candidate;
- deterministic CODE_IDENTIFIER auto eligibility;
- configured detection, lexical, context, final-score, and winner-margin thresholds;
- exact case-sensitive selected-candidate presence in the referenced currently available PRIMARY `NOTEBOOK_CODE` evidence block at resolution time;
- LLM judgment `SUPPORTED_CORRECTION`;
- current-lecture support `STRONG`;
- configured very-high confidence threshold;
- no `LLM_UNVERIFIED` authority.

If exact notebook-code provenance disappears, becomes inconsistent, or any semantic/deterministic gate fails, AUTO must fail closed and RAW remains in the resolved view through `REVIEW_REQUIRED`/`UNRESOLVED`. Stage 7.7 never mutates RAW and does not make Stage 7.6.1's heuristic `CODE_IDENTIFIER_LIKE` taxonomy an authority; human Gold Reference remains evaluation-only.
