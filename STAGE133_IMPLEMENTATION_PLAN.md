# Stage 13.3 Implementation Plan

Baseline: LectureVault 0.24.0 / schema v20 / `stage132-pass`.

## Recommended first implementation slice: Stage 13.3.1

1. Bump proposed package version to 0.25.0 and schema to v21 only in the implementation patch.
2. Add additive plan/history tables defined by `STAGE133_CONTRACT.md`.
3. Add `qa/planning.py` with immutable plan/subquestion models and deterministic validators.
4. Run Stage 13.1 seed retrieval before any planner provider call.
5. Preserve zero-call ABSTAIN for no-evidence/no-HOLD questions.
6. Add deterministic planner fast path for simple single-anchor questions.
7. Add strict structured planner for complex questions using only supplied candidate IDs and allowed relation vocabulary.
8. Persist planner provider usage and failures.
9. Add exact-request early reuse so repeated complex questions make zero provider calls.
10. Extend `show-qa-run` to reconstruct the validated plan and subquestions.
11. Keep actual answer/evidence behavior on the existing Stage 13.2 selector until Stage 13.3.2.

## Stage 13.3.1 acceptance focus

- Stage 13.2 simple `잔차가 뭐야?` remains behaviorally compatible.
- `프랑스의 수도는 어디야?` remains zero-provider-call `ABSTAINED`.
- a complex cross-lecture question produces a validated/persisted plan but cannot introduce evidence by itself.
- planner unknown IDs or relation types fail deterministically and persist a FAILED run when a provider call occurred.
- exact-repeat complex request can reuse before a planner call.
- v20 -> v21 migration preserves existing Stage 13.2 history exactly.
- Stage 13.1 `search` remains provider-free/read-only.

Do not implement Stage 13.3.2 graph expansion in the same patch unless Stage 13.3.1 passes independently.
