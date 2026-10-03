# Apply Stage 13.4.2 — Follow-up Resolver

Baseline: Stage 13.4.1 PASS (`0.28.0`, schema v22).
Target: LectureVault `0.29.0`, schema remains v22.

## Scope

Stage 13.4.2 resolves bounded conversational follow-ups into standalone questions before invoking the existing grounded-Q&A pipeline.

- self-contained messages remain `DIRECT` with zero resolver calls;
- follow-ups may become `CONTEXT_RESOLVED` using at most six prior completed turns;
- prior assistant answer text and citations are never passed to the resolver and never become evidence;
- `UNRESOLVED` ambiguity is persisted with a clarification question and creates no grounded-Q&A run;
- resolved lecture identifiers must already occur in the current/prior conversation metadata and belong to the pinned search corpus;
- context references are persisted for audit and reconstructed by `show-qa-session`;
- explicit lecture scope in a resolved follow-up overrides a session default lecture unless the current command supplied an explicit `--lecture-id`.

## Apply

Overlay the Stage 13.4.2 files onto the existing project and reinstall the editable package.

No database migration is required because Stage 13.4.1 already introduced the session/resolution/context-ref tables in schema v22.

## Verify

1. `python -m pip install -e .`
2. confirm `lecturevault.__version__ == 0.29.0` and `SCHEMA_VERSION == 22`
3. run the focused Stage 13.2–13.4.2 regression suite
4. run full `pytest -q`
5. verify `git diff --check`
6. perform live session acceptance with an explicit follow-up, a comparison follow-up, and an ambiguous clarification case

Expected Windows/Python 3.11 full-suite target from the Stage 13.4.1 authoritative baseline: `462 passed, 0 skipped, 0 failed, 0 errors`.
