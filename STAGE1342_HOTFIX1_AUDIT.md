# Stage 13.4.2 Hotfix 1 Audit

## Purpose

Fix the live failure where an ambiguous follow-up such as `그건?` could cause the resolver to select a referent that was not present in the referenced prior turn. The strict validator correctly rejected the referent, but the rejection escaped as a `RuntimeError` and produced `FOLLOWUP_RESOLVER_FAILED` instead of a safe clarification path.

## Contract

Invalid resolver output is not trusted or silently repaired into a resolved question. Instead it is downgraded to:

- `resolution_mode=UNRESOLVED`
- `qa_run_pk=NULL`
- turn `error_code=FOLLOWUP_UNRESOLVED`
- clarification question persisted
- no accepted context refs
- provider usage/request IDs preserved
- raw resolver payload and validation error persisted for audit

A provider transport/runtime failure remains `FOLLOWUP_RESOLVER_FAILED`; this hotfix only handles invalid resolver payloads after a successful provider response.

## Regression coverage

- resolver references a lecture outside the selected search corpus -> safe unresolved
- resolver borrows a concept not present in the referenced prior turn -> safe unresolved
- resolver references a turn outside the bounded context window -> safe unresolved
- no new `grounded_qa_runs` row is created for these unresolved turns
- Stage 13.4.1 DIRECT/session behavior remains unchanged
- Stage 13.2 through Stage 13.3.3 focused regressions remain unchanged

## Local diagnostic result

- `tests/test_stage1342_followup_resolver.py`: 13 passed
- Stage 13.4.1 + 13.4.2: 18 passed
- Stage 13.2 + 13.3.1: 17 passed
- Stage 13.3.2 + 13.3.3: 16 passed
- Focused aggregate: 51 passed, 0 skipped, 0 failed, 0 errors

Windows authoritative target after adding one regression test to the prior 462-test baseline:

`463 passed, 0 skipped, 0 failed, 0 errors`
