# Stage 10.1 Audit

## Scope

Implemented the deterministic foundation for independent verification and publication gating.

### Added

- SQLite schema v12, additive over Stage 9 schema v11.
- Versioned verification runs pinned to Canonical / claim run / grouping run / Stage 9 note artifact hashes.
- Five verification dimensions and four verdicts.
- Exact evidence mappings for Canonical transcript, atomic claims, bilingual summary units, PRIMARY resource blocks, and AI enrichments.
- Mandatory verification-coverage validation for every atomic claim, English summary unit, EN/KO pair, and AI enrichment.
- Deterministic selective publication gates (`READY`, `HOLD`, `OMIT`, `READY_WITH_HELD_SECTIONS`).
- AI-only degradation: failed AI enrichment is omitted without automatically holding the grounded lecture section.
- Deterministic JSON/Markdown verification report and publication-gate materialization with SHA-256 reuse checks.
- Multilingual acceptance coverage, including Korean-source claims.

### Explicitly not implemented in Stage 10.1

- LLM semantic verifier.
- Automatic PRIMARY retrieval/ranking for verification.
- External web/paper verification.
- Automatic correction of lecture claims or Stage 9 draft text.
- Obsidian publication.

## Safety properties

- Completed Stage 8/9 rows and artifacts are immutable verification inputs.
- A grounded claim can be `CLAIM_GROUNDING/SUPPORTED` while simultaneously receiving `RESOURCE_CONSISTENCY/CONTRADICTED`.
- Non-supported lecture-derived verdicts hold only affected sections; safe sections remain separable.
- Korean-only/mixed-language source claims are valid verification targets and are not forced through an English-only path.
