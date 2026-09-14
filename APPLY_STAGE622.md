# LectureVault Stage 6.2.2 — Safe Semantic Canonical Families

Overlay on top of LectureVault 0.11.2.

Changes:
- package 0.11.3
- semantic policy `stage622-llm-semantic-v3`
- prompt `stage622-semantic-v3`
- hybrid routing `stage622-hybrid-semantic-v3`
- prompt explicitly separates lecture relevance from canonical phrase normalization
- each candidate receives deterministic `canonical_options`; the LLM may only choose self or a safe option
- canonical options are limited to morphology-equivalent or same-block contiguous phrase families
- options outside the semantic request budget are removed before the API call
- existing deterministic provenance guard remains authoritative
- no term-specific blacklist or whitelist was added
- HIGH/MEDIUM-only emission from Stage 6.2.1 is unchanged
- cache key changes because prompt/policy/request payload change; first production rerun should call the API once
