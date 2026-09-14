# Stage 6.2 Hotfix 1 — Partial Structured-Output Tolerance

Version: 0.11.1
Semantic policy: stage62-llm-semantic-v1.1

Fixes production acceptance failure where a successful OpenAI Responses API call omitted one candidate from the decisions array.

Policy:
- unknown term_pk: hard error
- duplicate term_pk: hard error
- invalid relevance/canonical target: hard error
- omitted candidate(s): deterministic passthrough for only those candidates
- omission is recorded in audit as `semantic_missing_fallback_to_deterministic`
- semantic report records `missing_candidate_count` and `missing_term_pks`
- successfully returned LLM decisions remain usable; no fabricated relevance is assigned to omitted terms
