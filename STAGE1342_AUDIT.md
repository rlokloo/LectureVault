# Stage 13.4.2 Audit — Follow-up Resolver

## Contract

- conversation context is query-resolution metadata only, never answer evidence;
- self-contained questions stay `DIRECT` with zero resolver calls;
- contextual follow-ups use at most six prior completed turns;
- resolver input excludes prior assistant answer text and citations;
- context refs are restricted to earlier completed turns in the same session;
- multiple referents of the same role from one prior turn remain independently auditable;
- resolved lecture identifiers must belong to the pinned search corpus and must already occur in current/prior context;
- a lecture explicitly resolved from the current follow-up overrides the session default lecture, unless the caller supplied an explicit per-turn lecture filter;
- ambiguous follow-ups persist `UNRESOLVED` + clarification and create no grounded-Q&A run;
- invalid resolver output preserves provider usage/raw output for audit and fails closed.

## Implementation

- `OpenAIGroundedQABackend.resolve_followup()` uses strict structured output;
- `ConversationalQAService.ask()` routes `DIRECT` / `CONTEXT_RESOLVED` / `UNRESOLVED`;
- bounded resolver input contains only prior user messages, prior resolved questions, and lecture scope metadata;
- persisted `grounded_qa_turn_context_refs` record exactly which earlier turns supplied referents;
- `show-qa-session` surfaces resolution mode, resolver usage, resolved question, and context refs;
- existing `ask_direct()` remains available for Stage 13.4.1 compatibility;
- grounded retrieval/generation/verification is rerun from the resolved standalone question; prior assistant output is never copied as evidence.

## Regression coverage

`tests/test_stage1342_followup_resolver.py` contains 12 tests covering:

- provider-free DIRECT fast path;
- contextual rewrite and grounded-Q&A reuse;
- prior assistant answer/citation exclusion;
- ambiguous clarification without a Q&A run;
- follow-up with no prior context;
- explicit lecture scoping;
- invented/out-of-corpus lecture rejection;
- borrowed referent rejection;
- six-turn context bound;
- persisted context-ref reconstruction;
- multiple same-role referents from one prior turn;
- session-default lecture override and Korean follow-up heuristics.

Relevant Stage 13.2–13.4.2 focused regression in the diagnostic environment: `50 passed, 0 skipped, 0 failed, 0 errors`.

Full split-suite diagnostic result in the Linux/Python 3.13 environment: `456 passed, 4 skipped, 0 failed, 0 errors`. The authoritative Windows/Python 3.11 target is `462 passed, 0 skipped, 0 failed, 0 errors`.

## Version

- LectureVault 0.29.0
- SQLite schema v22 (unchanged)
