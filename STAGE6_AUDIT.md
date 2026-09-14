# Stage 6 Audit — Grounded Course Lexicon

## Scope

Stage 6 adds a deterministic, provenance-preserving course technical lexicon. It does not implement the Stage 7 Ambiguity Resolver.

### Inputs

- latest parsed Stage 5 `resource_blocks`;
- latest completed Stage 5.5 visual analysis per visual, when available;
- resource type, file name and page/slide/cell provenance.

### Outputs

- versioned course lexicon JSON under `data/lexicon/<COURSE>-<TERM>/`;
- SQLite schema v5 tables:
  - `course_lexicon_builds`;
  - `course_lexicon_terms`;
  - `course_lexicon_aliases`;
  - `course_lexicon_evidence`;
- ranked keyword selections for downstream STT / ambiguity context.

## Safety / grounding rules

1. Terms must originate in Stage 5 textual course evidence.
2. Stage 5.5 visual-analysis text may increase support for an already text-grounded term, but does not create a new term by itself.
3. Explicit written acronym pairs such as `Autocorrelation Function (ACF)` create grounded aliases.
4. Exact duplicate resource files (same SHA-256) are deduplicated for term frequency/support.
5. `TABLE_PREVIEW` rows are excluded from term mining; schema/column information remains available through `TABLE_SCHEMA`.
6. No LLM call is required to build the Stage 6 lexicon.

## Ranking

The baseline score combines:

- weighted course-resource occurrence;
- resource diversity;
- optional visual support;
- explicit acronym-pair evidence;
- modest phrase/acronym bonuses.

`lexicon-keywords` then adds routing boosts from:

- exact/query/transcript context match;
- token overlap;
- lecture-sequence-derived week and resource filename hints (`W1+2`, `W4-5`, `Week02`, etc.);
- acronym aliases useful to ASR.

These scores are routing heuristics, not probabilities.

## Acceptance criteria

- package version: `0.9.0`;
- SQLite schema v5 migration preserves prior data;
- all regression tests pass;
- `build-lexicon` creates a non-empty lexicon on TSDA resources;
- common course terms appear with sensible canonical forms;
- explicit aliases such as ACF/PACF/OLS are linked when present in source materials;
- `show-lexicon-term` reports source provenance;
- unchanged rebuild returns `reused=true`;
- `lexicon-keywords --lecture-id ...` returns a bounded relevant subset;
- no course resource, transcript, visual, DB, or `.env` is staged in Git.

## Deferred to Stage 7

- acoustic/ASR ambiguity detection;
- candidate generation for uncertain transcript spans;
- semantic-risk weighting for negation/numbers/formulas;
- human Review Console integration;
- correction memory.
