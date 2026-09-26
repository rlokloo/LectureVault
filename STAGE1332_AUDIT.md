# Stage 13.3.2 Audit — Multi-hop Retrieval Executor

## Baseline

- Accepted Stage 13.3.1 baseline: LectureVault 0.25.0 / schema v21.
- Stage 13.3.1 query planning remains the only source of executor instructions.
- Stage 13.2 evidence selection and answer-unit grounding remain authoritative.

## Added behavior

- deterministic execution of closed retrieval operations;
- maximum graph depth of two hops;
- cycle guard that traverses each relation PK at most once per subquestion execution;
- graph-run isolation to the search-corpus-pinned graph for each lecture;
- relation eligibility requires `knowledge_relation -> knowledge_relation_evidence -> SUPPORTED atomic claim -> exact CLAIM_SUPPORT evidence`;
- final-resolution HOLD sections are navigation-ineligible;
- endpoint concepts require separately fetched section evidence before their descriptive claims enter answer context;
- graph-active selection allows only relation PKs that passed executor provenance validation;
- retrieval operations persisted to `grounded_qa_retrieval_steps` and subquestions updated to EXECUTED/UNRESOLVED;
- `show-qa-run` reconstructs persisted retrieval steps without re-executing retrieval;
- exact-repeat reuse clones retrieval-step audit records with new row identities and zero provider calls.

## Focused verification

Stage 13.3.2 dedicated tests:

```text
LectureVault test summary: 4 passed, 0 skipped, 0 failed, 0 errors
```

Stage 13.1 retrieval regression:

```text
LectureVault test summary: 8 passed, 0 skipped, 0 failed, 0 errors
```

Stage 13.2 + 13.3.1 regression:

```text
LectureVault test summary: 17 passed, 0 skipped, 0 failed, 0 errors
```

Focused Stage 13.1–13.3.2 total: 29 passing tests.

## Full regression in diagnostic Linux environment

All 77 test files were executed in bounded batches:

```text
LectureVault diagnostic aggregate: 427 passed, 4 skipped, 0 failed, 0 errors
```

The four skips are environment/GUI-related in the Linux diagnostic environment. The accepted Windows Stage 13.3.1 baseline was 429 passed / 0 skipped and Stage 13.3.2 adds four tests, so the Windows/Python 3.11 acceptance target is:

```text
LectureVault test summary: 433 passed, 0 skipped, 0 failed, 0 errors
```

## Deferred by contract

Stage 13.3.2 does not classify cross-lecture differences and does not compute COMPLETE/PARTIAL/NONE subquestion coverage. Those remain Stage 13.3.3 responsibilities. The planner remains non-evidentiary and cannot authorize answer prose.
