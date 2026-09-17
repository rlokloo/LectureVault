# Stage 9 Contract — Bilingual Structured Note Generation

## Scope

Stage 9 converts completed, immutable Stage 8 grounded atomic claims and concept groups into a **versioned bilingual note draft**. Stage 9 does not publish, independently verify, or overwrite a user-edited Obsidian note. Independent verification and the publication gate remain Stage 10 responsibilities.

Stage 9.1 implements the deterministic storage/provenance/materialization foundation. Stage 9.2 adds grounded concept-scoped multilingual bilingual synthesis on top of the same schema v11 foundation.

## Pinned inputs

Every note-generation run must pin one completed chain:

1. Canonical transcript PK + immutable artifact SHA-256;
2. completed atomic-claim extraction run;
3. exact claim snapshot SHA-256;
4. completed concept-grouping run;
5. immutable concept-grouping artifact SHA-256.

A source hash or artifact mismatch blocks note materialization. Stage 9 never reruns STT and never mutates Stage 8 claims, evidence, relations, or concept memberships.

## Multilingual source contract

Lecture speech is not assumed to be English-only.

- RAW/Canonical/atomic claims preserve the source language.
- English-only, Korean-only, and English/Korean mixed concepts are valid Stage 9 inputs.
- A Stage 9 English summary may be supported by claims whose `source_language` is `en`, `ko`, `mixed`, or another preserved language label.
- Final note order remains **English -> Korean -> Additional Explanation — AI (Korean)**.
- For Korean-source claims, Stage 9.2 must synthesize English first, produce the aligned Korean summary, and compare the Korean output back against the original Korean supporting claims to reduce round-trip meaning drift.
- EN and KO summary units in one pair must reference the exact same supporting claim set.

## Note structure

Top-level sections are separated by Stage 8 concept class:

1. `ACADEMIC` -> `Academic Concepts`
2. `LAB_PROCEDURE` -> `Lab / Practice`
3. `ADMINISTRATIVE` -> `Course Administration`
4. `OTHER` -> `Other`

Every Stage 8 concept group appears exactly once as one Stage 9 note section. Stage 9 does not regroup concepts.

Each concept section contains:

- English summary units;
- aligned Korean summary units;
- optional/required AI enrichment according to class;
- complete claim coverage metadata;
- compact lecture-evidence audio ranges.

## Summary pairing

Summary units are versioned DB records with:

- `pair_id`;
- `language = EN | KO`;
- `unit_type = BULLET | STEP`;
- deterministic position;
- summary text.

Each pair must contain exactly one EN and one KO unit of the same unit type. Both members of the pair must reference the exact same set of supporting atomic claims.

`LAB_PROCEDURE` may use `STEP`; other sections may use bullets. Stage 9.2 decides the final unit type from the concept semantics.

## Grounding and coverage

Every stored summary unit must reference at least one atomic claim from its own Stage 8 concept group. Cross-concept claim support is rejected.

Every source atomic claim receives exactly one coverage status:

- `USED_IN_SUMMARY`: directly supports at least one EN/KO summary pair;
- `SUPPORTING_ONLY`: retained as relevant context but not directly summarized;
- `REDUNDANT`: semantically redundant for the human-readable synthesis.

The set of `USED_IN_SUMMARY` claims must exactly equal the set of claims referenced by summary-unit mappings. Claims are never deleted because they are redundant.

## AI Additional Explanation

AI enrichment is structurally separate from lecture-derived summary text.

- language: Korean only;
- basis: `AI_GENERAL_KNOWLEDGE`;
- `ACADEMIC`: at least one enrichment required in the finalized Stage 9 draft;
- `LAB_PROCEDURE`: enrichment optional;
- `ADMINISTRATIVE` and `OTHER`: enrichment prohibited.

AI enrichment must never be represented as something the lecturer said.

## Audio provenance

The human-readable note shows source-audio ranges at the concept level. These are **source chunk envelopes, not exact sentence timestamps**.

Rules:

- multiple claims from the same segment -> show that segment once;
- different segments -> show each segment independently even when time ranges overlap;
- never merge C0004/C0005/C0006 into one long time range merely because their chunk envelopes overlap;
- a source claim marked `OVERLAP_DUPLICATE_OF` is suppressed from the human-facing audio list while the relation remains preserved in the structured provenance;
- structured artifacts retain claim IDs, source languages, segment IDs, exact Stage 8 evidence spans/excerpts indirectly through pinned claim provenance, and chunk start/end times.

Example:

```text
🎧 Original audio
- 10:00–13:30 · C0004
- 13:20–16:50 · C0005
- 16:40–20:10 · C0006

※ Chunk-level evidence ranges; not exact sentence timestamps.
```

## Draft-only publication semantics

Stage 9 artifacts are always `DRAFT_ONLY`. A fluent note is not a verified note. Stage 10 performs independent verification and publication gating.

## Stage 9.1 persistence model

SQLite schema v11 adds:

- `note_generation_runs`
- `note_concept_sections`
- `note_summary_units`
- `note_summary_unit_claims`
- `note_claim_coverage`
- `note_ai_enrichments`

The migration is additive. Stage 8 data is preserved.

## Stage 9.1 artifacts

Deterministic materialization writes:

```text
data/notes/drafts/<lecture_id>/<note_run_pk>/
  structured_note.json
  note_preview.md
```

The structured JSON retains full Stage 9 provenance and coverage. The Markdown preview is for human inspection only and is not an Obsidian publication artifact.

## Stage 9.1 acceptance gates

A note run cannot finalize unless all of the following hold:

- exact Canonical/claim/grouping provenance is pinned and intact;
- one note section exists for every concept group;
- every atomic claim has exactly one coverage record;
- every concept section has at least one EN/KO pair;
- every EN/KO pair has exactly one EN and one KO unit;
- pair members use the same unit type and exact same supporting claim set;
- every summary unit has >=1 supporting claim from its own concept group;
- `USED_IN_SUMMARY` exactly matches mapped support claims;
- every `ACADEMIC` section has Korean AI enrichment;
- `ADMINISTRATIVE`/`OTHER` sections have no AI enrichment;
- audio evidence is deduplicated by segment only, never merged across distinct segment IDs;
- existing Stage 8 claims/grouping remain immutable;
- final artifacts are `DRAFT_ONLY`.

## Stage 9.2 synthesis contract

Stage 9.2 performs one independent provider synthesis per concept group. A concept response contains a Korean display title, one or more aligned EN/KO summary pairs, complete claim-coverage decisions, and class-gated Korean AI enrichment.

### Provider boundary

The provider may generate only human-readable language and coverage decisions. It may not create trusted claim IDs outside the input concept, character spans, timestamps, segment IDs, or provenance. All claim membership and audio evidence remain deterministic Stage 8/9.1 data.

### Multilingual alignment

- Source claims may be `en`, `ko`, `mixed`, or another preserved label.
- English synthesis uses the complete grounded claim set regardless of source language.
- Each Korean unit is paired with one English unit and shares the exact same supporting claims.
- When Korean/mixed claims support a pair, the Korean output must be checked against those original claims directly; simple English-to-Korean back-translation is not an acceptable generation policy.

### AI enrichment policy

Stage 9.2 v1 requires 1–3 Korean AI enrichment entries for `ACADEMIC` concepts and prohibits AI enrichment for `LAB_PROCEDURE`, `ADMINISTRATIVE`, and `OTHER`. This is intentionally more conservative than the Stage 9.1 storage model, which technically permits optional lab enrichment.

### Per-concept cache and repair

Each concept has a content-addressed cache identity containing its immutable concept/claim snapshot plus model, reasoning effort, prompt SHA, output-schema SHA, and generator version. Invalid structured output receives at most one repair call by default. A failed concept blocks the note run; already valid per-concept cache entries remain reusable. No note section/summary/coverage/enrichment rows are persisted until every concept response has passed validation.

### Deterministic validation

Before persistence, LectureVault requires:

- every supporting claim ID belongs to the current concept;
- every source claim appears exactly once in `claim_coverage`;
- `USED_IN_SUMMARY` exactly equals the union of summary supporting claims;
- every summary pair contains non-empty EN and KO text and >=1 supporting claim;
- academic concepts have Korean AI enrichment;
- non-academic concepts have no AI enrichment in Stage 9.2 v1;
- Stage 8/9.1 source provenance remains unchanged.

### Reuse and publication

An identical completed note run reuses the immutable note artifacts without provider calls. Stage 9.2 outputs remain `DRAFT_ONLY`; factual, support/contradiction, translation, and publication verification remain Stage 10 responsibilities.
