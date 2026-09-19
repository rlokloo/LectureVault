# Stage 10.2.1 Audit

## Scope

Semantic-policy hardening only. SQLite schema remains v12 and Stage 10.1 persistence/publication-gate structures are unchanged.

## Hardening

1. Resource silence/incomplete coverage is structurally distinct from material mismatch.
2. The verifier returns a resource relation type; code deterministically derives the stored verdict.
3. Conservative entailed paraphrases are permitted for summary grounding when they add no new semantic commitments.
4. Claim grounding remains strict to exact Canonical excerpts; external speaker/context metadata cannot fill gaps.
5. Contract, verifier, prompt and cache identities are versioned so Stage 10.2 caches/runs cannot be silently reused.

## Required acceptance

- all four resource relation types map to the intended verdict;
- `SILENT_OR_INCOMPLETE` remains informational/non-blocking;
- `MATERIAL_QUALIFICATION_MISMATCH` remains blocking;
- unknown resource relation types are rejected;
- hardened prompt explicitly preserves entailment and exact-excerpt attribution rules;
- Stage 10.1 + 10.2 + 10.2.1 focused tests pass;
- full regression passes.
