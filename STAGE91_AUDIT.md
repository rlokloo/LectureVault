# Stage 9.1 Audit

Implemented deterministic bilingual-note foundation over immutable Stage 8 outputs.

## Implemented

- additive SQLite schema v11;
- pinned Canonical / claim-run / grouping-run note identity;
- Canonical and grouping-artifact integrity checks;
- deterministic Stage 8 claim-snapshot revalidation;
- one note section per concept group;
- EN/KO paired summary-unit storage;
- concept-scoped supporting-claim mappings;
- complete claim coverage states (`USED_IN_SUMMARY`, `SUPPORTING_ONLY`, `REDUNDANT`);
- structurally separate Korean AI enrichment;
- AI enrichment prohibited for administrative/other sections;
- multilingual source claims (`en`, `ko`, `mixed`) accepted without English-only assumptions;
- exact EN/KO support-set equality validation;
- concept-level audio provenance deduplicated by segment only;
- overlapping adjacent chunk envelopes remain separate for audio navigation;
- overlap-duplicate source claims suppressed from human-facing audio ranges;
- deterministic `structured_note.json` and `note_preview.md` materialization;
- `DRAFT_ONLY` artifact semantics;
- completed artifact tamper checks on reuse.

## Explicitly not implemented in Stage 9.1

- LLM English synthesis;
- Korean translation/alignment generation;
- automatic Korean-source round-trip consistency judgment;
- automatic AI enrichment generation;
- Stage 10 factual/translation verification;
- Obsidian publication.

Those remain later Stage 9 / Stage 10 / Stage 11 responsibilities.
