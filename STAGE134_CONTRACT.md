# Stage 13.4 Contract — Conversational Grounded Q&A

## Goal
Add multi-turn conversational use on top of Stage 13.3 without allowing conversation text to become evidence.

## Core invariant
Previous turns may help resolve what the current user means, but **only current-turn grounded retrieval may support the answer**. Conversation history, prior answers, and resolver output are never citation-eligible evidence.

## Slices
1. **Stage 13.4.1 Session Foundation** — immutable session/turn/resolution history; DIRECT turns only.
2. **Stage 13.4.2 Follow-up Resolver** — resolve ellipsis/anaphora from a closed referent catalog derived from prior grounded turns.
3. **Stage 13.4.3 Conversational Grounding Hardening** — resolver audit, ambiguity handling, context/reuse regression, end-to-end follow-up acceptance.

## Session contract
- A session is pinned to one completed `search_corpus_run_pk`.
- A session may have an optional default lecture filter.
- Every user message creates a new immutable turn row.
- Every completed turn points to exactly one immutable `grounded_qa_run`.
- Closing a session prevents new turns; prior history remains readable.

## Turn-resolution contract
- `DIRECT`: `resolved_question == original_message`; provider calls = 0; prior turns are not consulted.
- `CONTEXT_RESOLVED`: reserved for Stage 13.4.2; resolver context is auditable but not evidence.
- `UNRESOLVED`: reserved for Stage 13.4.2; no fabricated standalone question.

## Evidence firewall
- Prior answer text is never inserted into `GroundedContext.evidence_items`.
- Resolver output is never citation eligible.
- Every factual answer unit still passes Stage 13.2 grounding and Stage 13.3 provenance/coverage checks.
- Existing `ANSWERED / HELD / ABSTAINED` semantics are unchanged.
