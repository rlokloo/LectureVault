# Stage 6.2.2 audit

Local verification on reconstructed 0.11.2 tree:

- targeted semantic/router regressions: PASS
- full suite: 149 passed, 1 skipped
- skipped test: PySide6 unavailable in Linux verification environment
- no production OpenAI request was made during local verification

New regression coverage:
- prompt states canonicalization is phrase normalization rather than ontology mapping
- request payload exposes only deterministic safe canonical alternatives
- alternatives outside the semantic request budget are pruned
- unrelated concepts are not exposed as canonical alternatives
- `Least Squares` can canonicalize to `Least Squares Estimation` when the LLM chooses the safe source-complete family target
- provenance guard remains in place after the LLM decision
