# Stage 13.3.3 Audit — Cross-Lecture Comparison & Coverage

## Scope

- grounded comparison analyzer with four fixed variation classes;
- exact comparison-side evidence binding;
- comparison metadata remains non-evidentiary;
- answer units bind to exact subquestion IDs;
- comparative units require citations from every validated side;
- subquestion coverage and aggregate COMPLETE/PARTIAL/NONE metrics;
- reuse clones comparison evidence, coverage, and answer-unit/subquestion bindings;
- CLI history reconstruction includes comparison and coverage diagnostics;
- Stage 10.3 HOLD remains semantically separate from comparison variation.

## Persistence

Uses the schema-v21 tables introduced in Stage 13.3.1:

- `grounded_qa_comparisons`
- `grounded_qa_comparison_evidence`
- `grounded_qa_answer_unit_subquestions`

No schema migration is required from the accepted Stage 13.3.2 baseline.

## Hardening

- comparison analyzer output is closed to four variation classes;
- every returned comparison side must reference only evidence stored for that same side;
- every expected side must be present;
- a model cannot bypass multi-side citation validation by setting `is_comparative=false` when a validated comparison assessment exists;
- comparison identity is reconstructed from subquestion bindings after persistence/reuse;
- unsupported or malformed comparison analysis persists a FAILED Q&A run with provider accounting.

## Acceptance target

Windows / Python 3.11 remains authoritative for final acceptance. Full test summary must explicitly show passed/skipped/failed/errors counts.

## Container diagnostics

- Stage 13.3.3 focused tests: 9 passed, 0 skipped, 0 failed, 0 errors.
- Stage 13.2 regression: 12 passed.
- Stage 13.3.1 regression: 5 passed.
- Stage 13.3.2 regression: 7 passed.
- Full 78-file suite, executed in bounded groups in the Linux diagnostic environment before the final extra Stage 13.3.3 contract test: 438 passed, 4 skipped, 0 failed, 0 errors. The added final contract test passes independently, yielding an effective diagnostic total of 439 passed, 4 skipped, 0 failed, 0 errors.
- The four skips are optional GUI/environment-dependent tests in the Linux diagnostic environment. Windows/Python 3.11 remains authoritative.
- Expected Windows total from the accepted 436-test Stage 13.3.2 baseline plus nine new Stage 13.3.3 tests: 445 passed, 0 skipped, 0 failed, 0 errors.
- Python AST parsing and compileall pass for the source/test tree.
