# Stage 13.2 Audit — Grounded Q&A

## Scope

Stage 13.2 adds grounded Q&A over the existing Stage 13.1 deterministic search corpus. The implementation is additive and does not replace or mutate Stage 13.1 retrieval, historical claims, resolved notes, verification runs, concept graphs, publications, or user-edited artifacts.

## Version / schema

- package target: `0.24.0`
- schema: v20
- new tables:
  - `grounded_qa_runs`
  - `grounded_qa_evidence`
  - `grounded_qa_answer_units`

The v19→v20 test removes only the synthetic test Q&A tables, marks a fixture DB as v19, verifies Stage 13.1 retrieval still works without migration, then initializes v20 and confirms the original search-corpus membership lineage is byte-for-value preserved.

## Evidence contract

Grounded Q&A starts from `SearchRetriever` but does not trust search presentation state as the final publication decision. For each selected search-corpus membership it:

1. verifies that the hit remains inside the pinned lecture/graph lineage;
2. loads and SHA-256 checks the completed final verification-resolution artifact;
3. applies `effective_held_section_pks` and `accepted_warning_section_pks` from that final resolution;
4. excludes AI enrichment from answer evidence;
5. allows only independently supported atomic claims with exact `CLAIM_SUPPORT` evidence;
6. applies an approved `REVISE_CLAIM_TO_EVIDENCE` override only in the Q&A effective view without mutating the original atomic claim;
7. validates relation → relation-evidence → claim → claim-evidence binding and records the actual resolved section owning the supporting claim;
8. packs only bounded, provenance-complete evidence items and hashes the actual prompt context including an explicit lecture filter.

Final HOLD sections are never citation-eligible. Accepted resource-consistency warnings are retained as warnings rather than being converted into HOLD.

## Answer contract

Outcomes are separated as:

- `ANSWERED`: every factual answer unit carries one or more exact packed citation IDs and a second grounding-verifier call returns `SUPPORTED` for the full unit;
- `HELD`: relevant final-resolution HOLD evidence prevents the requested assertion;
- `ABSTAINED`: permitted lecture evidence is insufficient and no relevant HOLD is the reason.

The generation and verification prompts both prohibit outside knowledge. Cross-lecture differences must remain attributed. Provider errors, invalid structured output, and failed grounding verification produce a persisted `FAILED` run rather than an abstention.

## History / reuse

Every request creates a new `grounded_qa_runs` row. Reuse requires an exact cache key covering:

- Stage 13.2 contract, selector, packer, answer-prompt, and verifier-prompt versions;
- provider/model/reasoning settings;
- search-corpus PK;
- normalized question;
- explicit lecture filter;
- packed context hash.

A reused request copies the immutable evidence and answer-unit snapshot into the new request row, records `reused_from_qa_run_pk`, and makes zero provider calls. Stored evidence snapshots contain the complete Q&A provenance object, so `show-qa-run` can reconstruct citations without rerunning retrieval. Grounding verdict/rationale is persisted per answer unit. Terminal completed/failed runs reject subsequent mutation through the Stage 13.2 store API.

## Existing search protection

`lecturevault search` remains wired to the Stage 13.1 read-only bootstrap. Stage 13.2 does not add provider calls, Q&A-history writes, schema initialization, or course upserts to that command. A v19-marked fixture remains searchable without being upgraded until an explicit write-capable initialization/Q&A path runs.

## Diagnostic verification in the patch environment

Environment used by the patch builder: Linux / Python 3.13.5. This is outside LectureVault's declared `>=3.11,<3.13` runtime and lacks PySide6, so it is diagnostic only; Windows/Python 3.11 remains the acceptance environment.

Focused Stage 13.1 + 13.2 contract suite:

```text
LectureVault test summary: 20 passed, 0 skipped, 0 failed, 0 errors
20 passed in 15.13s
```

Stage 13.2-only suite after hardening:

```text
LectureVault test summary: 12 passed, 0 skipped, 0 failed, 0 errors
12 passed in 9.64s
```

All 75 test files were then executed in bounded batches to avoid the host command-duration limit. Aggregate result:

```text
LectureVault test summary: 418 passed, 4 skipped, 0 failed, 0 errors
```

The four Linux skip events are PySide6-dependent GUI tests/collection; the uploaded Windows Stage 13.1 baseline reported 412 passed / 0 skipped, and Stage 13.2 adds 12 tests. Therefore the local Windows/Python 3.11 acceptance target is:

```text
LectureVault test summary: 424 passed, 0 skipped, 0 failed, 0 errors
```

No live provider call was performed while building this patch.
