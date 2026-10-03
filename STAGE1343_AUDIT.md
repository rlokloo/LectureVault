# Stage 13.4.3 Audit — Conversational Grounding Hardening

## Baseline
- LectureVault 0.29.0
- SQLite schema v22
- Stage 13.4.2 + Hotfix 1 PASS

## Implemented
- Added deterministic provider-free resolution for explicit lecture-only follow-ups such as `그럼 L9001에서는?` when the prior topic is safely recoverable.
- Added deterministic provider-free comparison resolution such as `L01이랑 비교하면?` when both the prior lecture and topic are safely recoverable.
- Added clarification-response recovery for an immediately preceding `FOLLOWUP_UNRESOLVED` turn without using prior assistant answer/citation text as evidence.
- Kept normal referent history restricted to completed grounded turns; failed/unresolved turns do not poison later referent selection.
- Hardened Korean lecture-token recognition when `L####` is followed by Korean postpositions.
- Preserved immutable session turns and underlying grounded-Q&A cache/reuse behavior.
- Kept schema at v22; no migration or historical-row rewrite.

## Evidence firewall
- Resolver context contains prior user message, resolved question, lecture scope, outcome, and explicit context references only.
- Prior assistant answer text and prior citation text are never supplied to follow-up resolution and never become citation-eligible evidence.
- Clarification metadata can affect query interpretation only; the recovered question still executes the normal grounded retrieval/Q&A pipeline.

## Focused regression added
`tests/test_stage1343_conversational_hardening.py` covers:
1. provider-free deterministic lecture follow-up;
2. provider-free deterministic comparison follow-up;
3. clarification response recovery;
4. unresolved-turn chain isolation;
5. adversarial prior-answer canary non-leakage;
6. exact-repeat deterministic follow-up reuse;
7. Korean full lecture-ID scoping with postpositions.
