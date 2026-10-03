# Stage 13.4 Implementation Plan

## 13.4.1 — Session Foundation
- schema v22 additive session tables
- `start-qa-session`, `ask-session`, `list-qa-sessions`, `show-qa-session`, `close-qa-session`
- DIRECT turn resolution only
- existing GroundedQAService remains authoritative
- session turn history + underlying Q&A reuse preserved

## 13.4.2 — Follow-up Resolver
- build closed referent catalog from prior grounded turns
- structured resolver for pronouns/ellipsis such as `그럼 L9001에서는?`
- validate selected referents against catalog
- persist context references and resolver cost/output
- resolved standalone question is retrieval input only, never evidence

## 13.4.3 — Conversational Grounding Hardening
- ambiguous/unresolvable follow-up handling
- provider-free lecture/comparison follow-up paths when deterministic resolution is sufficient
- clarification-response recovery after a safe unresolved turn
- failed/unresolved-turn referent-chain isolation
- exact-repeat and session-aware audit/reconstruction
- adversarial tests preventing prior answer leakage into resolver context or citations
- live multi-turn acceptance
