# LectureVault Stage 8 Contract

Version: `stage82-claim-extraction-v1`

Stage 8.0 foundation contract identifier retained in historical Stage 8.0 runs: `stage80-contract-v1`.

Stage 8 converts one explicitly selected immutable Canonical Transcript into grounded evidence spans and atomic lecture claims. Stage 8 does **not** perform publication verification or bilingual note generation.

## Fixed decisions

1. The only Stage 8 atomic claim type is `LECTURE_CLAIM`.
2. Claim categories are exactly: `DEFINITION`, `EXPLANATION`, `EXAMPLE`, `PROCEDURE`, `RESULT`, `ADMINISTRATIVE`, `OTHER`.
3. Stage 8 claim statuses are exactly: `EXTRACTED`, `UNCERTAIN`, `BLOCKED`.
4. Resource-only content is never materialized as a `LECTURE_CLAIM`. Resource material can be attached only as `RESOURCE_CONTEXT` or `CONFLICT_CONTEXT` evidence. Stage 10 owns independent verification verdicts such as SUPPORTED or CONTRADICTED.

## Input identity

Every extraction run pins:

- `lecture_pk`
- one `canonical_pk`
- Canonical artifact SHA-256
- Canonical text SHA-256
- Stage 8 contract version
- extractor version
- deterministic input hash
- optional `model_run_pk`

The Canonical artifact must belong to the same lecture and its artifact SHA-256 must match the row stored in `golden_transcript_versions` (legacy storage name retained for compatibility).

## Atomic claim contract

Each Stage 8 atomic claim stores:

- `claim_type=LECTURE_CLAIM`
- one of the seven claim categories
- language-neutral `claim_text`
- optional `source_language`
- optional concept key
- status: `EXTRACTED`, `UNCERTAIN`, or `BLOCKED`
- speaker role/label as attribution metadata, never as inferred identity
- an uncertainty reason for `UNCERTAIN` or `BLOCKED`

Stage 8 does not use `claim_text_en` as its canonical proposition field. English/Korean note rendering belongs to Stage 9.

## Transcript evidence contract

A finalized lecture claim must be grounded in Canonical transcript evidence. Canonical evidence uses:

- the same `canonical_pk` pinned by the extraction run
- the exact Canonical text SHA-256
- whole-Canonical `start_char` / `end_char` offsets (`[start, end)`)
- an excerpt
- optional `segment_id` and segment-local offsets
- optional `start_sec` / `end_sec` only as the source chunk evidence envelope

Stage 8 must not infer precise word/sentence timestamps from character offsets. Stage 8.1 validates that the excerpt equals the pinned Canonical text slice, derives the containing segment and segment-local coordinates, and preserves only the source chunk time envelope.

## Resource context contract

Resource evidence is structurally separate from transcript support.

- `PRIMARY_RESOURCE` must reference the exact `resource_pk` + bound `version_pk` + `block_pk` for that lecture.
- `COURSE_CONTEXT` must reference an exact resource version/block from the same course.
- Resource evidence uses `RESOURCE_CONTEXT` or `CONFLICT_CONTEXT`, never `CLAIM_SUPPORT`.
- A resource block cannot by itself create a `LECTURE_CLAIM`.
- Resource/transcript disagreement is recorded as conflict context; Stage 8 must not silently rewrite the lecture claim to match the resource.

## Ambiguity dependency contract

Claims may link to transcript ambiguities as `MEANING_CRITICAL` or `CONTEXTUAL` dependencies.

A claim with a meaning-critical unresolved ambiguity cannot be stored as confidently `EXTRACTED`; it must remain `UNCERTAIN` or `BLOCKED`. Accepted states are `AUTO_RESOLVED` and `MANUALLY_ACCEPTED`; other states are unresolved for this gate.

## Overlap contract

Chunk overlap must not be counted as a second independent lecture statement. Stage 8 stores an explicit `OVERLAP_DUPLICATE_OF` relation between duplicate claims from the same extraction run. Genuine repeated explanations at different moments are not automatically duplicates.

## Immutability and reuse

Stage 8.0 adds additive schema-v9 tables and preserves the pre-existing generic `claims`/`claim_evidence` tables. Stage 8 code writes only to the normalized Stage 8 tables. Extraction-run identity supports deterministic reuse; later Stage 8 patches will finalize run/artifact reuse behavior.

## Stage boundaries

- Stage 8: grounded extraction and uncertainty/conflict metadata.
- Stage 9: concept-wise English summary → Korean summary/translation → Korean AI additional explanation.
- Stage 10: independent support/contradiction verification and publication gate.

## Stage 8.0 acceptance scope

Stage 8.0 is accepted when tests prove:

1. schema v9 contains the normalized Stage 8 tables while retaining legacy claim tables;
2. the four fixed decisions are enforced by Python and SQLite contracts;
3. extraction runs reject wrong-lecture or wrong-SHA Canonical provenance and reuse identical identities;
4. Canonical evidence cannot be replaced by resource evidence and pins the extraction Canonical/text hash;
5. PRIMARY resource evidence requires the exact bound resource version/block;
6. meaning-critical unresolved ambiguity dependencies cannot attach to an `EXTRACTED` claim;
7. overlap-duplicate relations cannot cross extraction runs or self-reference;
8. Stage 7 regression tests continue to pass.

Exact excerpt-to-Canonical slicing and segment coordinate validation are implemented by Stage 8.1. Extraction artifact materialization, LLM extraction, concept grouping behavior, automatic ambiguity-overlap mapping, and end-to-end L01 execution remain later Stage 8 work.


## Stage 8.1 Canonical evidence locator

Stage 8.1 keeps SQLite schema v9 and adds no migration. Before a transcript evidence row is accepted, LectureVault now:

1. re-hashes the immutable Canonical JSON and requires it to match `golden_transcript_versions.sha256`;
2. requires JSON lecture/version/producer provenance to match the pinned DB row;
3. validates the embedded Canonical text SHA-256 and the sibling UTF-8 text artifact;
4. reconstructs whole Canonical text as the exact one-newline join of segment texts;
5. uses Python decoded-string character coordinates with half-open `[start, end)` semantics;
6. requires every evidence span to fall completely inside exactly one Canonical segment;
7. requires the stored excerpt to equal `canonical_text[start:end]` exactly;
8. derives segment-local offsets and the segment `start_sec`/`end_sec` chunk envelope instead of inferring word-level timestamps;
9. rejects ambiguous exact-text search unless a 1-based occurrence is explicitly selected;
10. revalidates all of the above inside the repository immediately before transcript evidence insertion.

Stage 8.1 does not deduplicate chunk overlap automatically and does not infer which pending ambiguity semantically affects a claim. It only exposes the frozen segment ambiguity metadata needed by later extraction logic.

## Stage 8.2 atomic claim extraction

Stage 8.2 keeps SQLite schema v9 and adds no migration. The Stage 8.2.1 hardening baseline is package 0.14.3.

The model is deliberately **not** trusted to return evidence coordinates. For each Canonical segment it may return only:

- one atomic `claim_text`;
- one of the seven fixed claim categories;
- one exact verbatim `evidence_excerpt` from that segment;
- source-language metadata;
- a minimal `concept_key`;
- optional exact PRIMARY resource block/excerpt references supplied in the request.

Character offsets, segment-local offsets and timestamps are absent from the model output schema. Stage 8.1 locates the verbatim excerpt deterministically. A claim candidate whose excerpt is absent or ambiguous inside the selected segment is rejected and is not inserted into `atomic_claims`.

Additional Stage 8.2 invariants:

1. PRIMARY resources are bounded context only. Their evidence rows use `RESOURCE_CONTEXT`; they can never satisfy `CLAIM_SUPPORT`.
2. Course-context material is not injected into the Stage 8.2 v1 model request. The schema still supports `COURSE_CONTEXT` for later grounded extensions.
3. The input identity includes the selected Canonical artifact/text hashes, PRIMARY exact-version snapshot, Canonical pending-ambiguity DB snapshot, model/reasoning settings, prompt SHA-256, output-schema SHA-256, speaker attribution metadata and extraction limits.
4. Provider calls are cached per segment using a content-addressed fingerprint. An identical completed extraction run reuses its immutable `atomic_claims.json` artifact without new provider calls.
5. A pending/raw-preserving ambiguity whose exact `raw_text` occurs inside the selected evidence excerpt creates a `MEANING_CRITICAL` dependency and forces `UNCERTAIN`. Pending ambiguities elsewhere in the segment do not automatically block unrelated evidence.
6. Overlap duplicate marking is deterministic and conservative: exact normalized evidence repetition is preferred; exact normalized claim text is secondary; source chunk envelopes must overlap. No fuzzy/semantic deduplication is performed in Stage 8.2 v1.
7. `EXTRACTED` is an extraction/storage state only. It is not a Stage 10 factual-verification verdict.
8. Before a run becomes `COMPLETED`, every stored claim must have Canonical `CLAIM_SUPPORT`, and no `EXTRACTED` claim may retain an unresolved meaning-critical dependency.

Stage 8.2 uses OpenAI Responses API Structured Outputs (`json_schema`) for the provider adapter. The deterministic provenance, locator, repository and artifact checks remain authoritative even when the model follows the schema.


## Stage 8.2.1 evidence-copy and reuse-accounting hardening

Stage 8.2.1 does not change SQLite schema v9 or the Stage 8 atomic-claim artifact schema. It hardens two observed production behaviors without weakening deterministic provenance:

1. `evidence_excerpt` remains model-proposed but is explicitly defined as a literal character-for-character copy operation. The provider prompt and JSON-schema description require the exact Python membership condition `evidence_excerpt in CANONICAL_TRANSCRIPT_SEGMENT` and explicitly forbid contraction changes, capitalization changes, punctuation/spacing normalization, dropped discourse words, ellipses, autocorrection, or paraphrase. Stage 8.1 exact location remains authoritative; no fuzzy or semantic repair is introduced.
2. Completed-run artifact reuse reports invocation accounting separately from source-artifact creation accounting. A reused invocation reports `provider_call_count=0`, zero invocation tokens and zero new cost. The original artifact-build statistics are exposed as `source_*` fields. The immutable source artifact is not rewritten for reporting.
3. Prompt SHA-256 and `prompt_version=stage821-atomic-claims-v2` are part of extraction identity, so the hardened prompt produces a new run/cache identity rather than silently reusing a run created under the Stage 8.2 v1 prompt.

These changes do not convert `EXTRACTED` into a factual-verification verdict and do not alter the PRIMARY-resource evidence policy.

## Stage 8.3 concept grouping hardening

Stage 8.3 advances SQLite to schema v10 and package 0.14.4. It does **not** rewrite Stage 8.2 atomic claims, evidence spans, claim status, or original `concept_key`. Instead it creates a separate versioned grouping layer:

- `concept_grouping_runs` pins one completed atomic-claim run and a deterministic claim/evidence snapshot hash;
- `concept_groups` stores a normalized display heading, stable deterministic concept ID, class, and note order;
- `concept_group_memberships` assigns every atomic claim to exactly one concept group for that grouping run.

The fixed concept classes are `ACADEMIC`, `LAB_PROCEDURE`, `ADMINISTRATIVE`, and `OTHER`. Deterministic preprocessing NFKC/case/punctuation-normalizes existing `concept_key` values and merges exact normalized keys into indivisible seed clusters. The model may merge seeds semantically across Canonical segments but may not split a seed, modify claims, or use PRIMARY resources/outside knowledge to create new content.

Deterministic post-validation is authoritative:

1. every supplied seed must appear exactly once and no invented seed is accepted;
2. a seed containing an `ADMINISTRATIVE` atomic claim is class-locked to `ADMINISTRATIVE`;
3. overlap-duplicate claims must end in the same concept group;
4. exact duplicate normalized headings within the same class are coalesced;
5. every atomic claim in the pinned extraction run must have exactly one membership before completion;
6. source atomic claims/evidence remain byte-for-byte/row-for-row unchanged;
7. grouping input identity includes the claim/evidence/relation snapshot, prompt/schema hashes, model/reasoning settings, and deterministic seed algorithm version;
8. completed grouping artifacts are SHA-256 checked before reuse, and reused invocations report zero new provider calls/tokens/cost.

Stage 8.3 intentionally does not expand resource evidence or perform factual verification. Resource-supported/contradicted verification remains Stage 10 work. Stage 9 consumes these normalized concept groups to generate concept-wise English → Korean → Korean AI additional-explanation sections.



## Stage 8.3.1 concept-class and granularity hardening

Stage 8.3.1 keeps SQLite schema v10 and advances package to 0.14.5. Existing Stage 8.3 grouping artifacts remain immutable and reusable under their original contract/version identity; the hardened grouper uses a new contract, grouper, prompt, cache, and artifact identity so production regrouping creates a new versioned run rather than overwriting the prior 21-group L01 artifact.

The key semantic correction is that **atomic `claim_category` and concept-group `concept_class` are separate axes**. An individual administrative utterance such as “today we will cover decomposition” may coexist inside an `ACADEMIC` Decomposition concept when the same deterministic seed/group contains substantive definitions or explanations. Therefore Stage 8.3.1 removes the previous per-claim/per-seed ADMINISTRATIVE class lock from both the model validator and repository membership layer.

Deterministic safety remains conservative:

1. every seed still appears exactly once and seeds remain indivisible;
2. a group composed only of seeds whose claims are all `ADMINISTRATIVE` must still be `ADMINISTRATIVE`;
3. overlap-duplicate seed pairs must remain in the same group;
4. exact duplicate normalized headings within the same class are coalesced;
5. every atomic claim still receives exactly one membership before completion;
6. atomic claims, evidence spans, claim status, and original `concept_key` are not rewritten.

The grouping prompt now applies a Stage-9 note-heading granularity test: related concepts are not merged merely because they are used together. In particular, Linear Trend Model, Ordinary Least Squares, and Prediction/Confidence Intervals should normally remain separate headings; Trend, Seasonality, and Residuals should not be collapsed into a generic parent heading; and software/tool topics primarily used to execute the lab (for example Drive mounting or YFinance data retrieval) should generally be `LAB_PROCEDURE`. These are semantic grouping instructions, not factual corrections of lecture claims.
