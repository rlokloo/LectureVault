# Stage 13.3.2 Hotfix 2 Audit

## Defect observed in live acceptance

A new relation question was planned as:

- `planner_mode=DETERMINISTIC`
- `kind=EVIDENCE_LOOKUP`
- `operations=[FETCH_SECTION_EVIDENCE]`

No `EXPAND_GRAPH` or provenance step ran, but relation citations from the seed retrieval bundle were still admitted into the answer context.

## Root cause

Two independent gaps:

1. deterministic relation-intent detection was too narrow;
2. the selector allowed seed relation citations whenever executor relation scope was inactive.

## Fix

- broaden deterministic relation-intent recognition and generate a canonical one-hop relation plan;
- always pass the executor's validated relation allow-list to the evidence selector, including an empty set;
- remove fallback admission of unvalidated relations from locally fetched hits.

## Verification

- Stage 13.3.2 tests: 7 passed, 0 skipped, 0 failed, 0 errors.
- Stage 13.2 + 13.3.1 + 13.3.2 focused tests: 24 passed, 0 skipped, 0 failed, 0 errors.
- Stage 13.1 retrieval regression: 4 passed, 0 skipped, 0 failed, 0 errors.
- AST / compileall: PASS.

Windows full-suite target after adding two regression tests: 436 passed, 0 skipped, 0 failed, 0 errors.
