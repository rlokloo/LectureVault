# Stage 13.3 Contract — Query Planning, Multi-hop Retrieval, and Cross-Lecture Comparison

## 0. Status and baseline

This document defines the Stage 13.3 implementation contract. It does **not** change the currently accepted runtime by itself.

Accepted baseline before Stage 13.3 implementation:

- LectureVault `0.24.0`
- SQLite schema `v20`
- Stage 13.2 tag: `stage132-pass`
- Stage 13.2 outcomes: `ANSWERED`, `HELD`, `ABSTAINED`
- Stage 13.1 deterministic `SearchRetriever` remains the retrieval foundation
- Stage 13.2 final-resolution/evidence/citation rules remain authoritative

Proposed implementation target after Stage 13.3 is accepted:

- LectureVault `0.25.0`
- SQLite schema `v21`

`0.25.0` / schema `v21` are targets only until the implementation patch passes Windows/Python 3.11 acceptance and is committed/tagged.

---

## 1. Purpose

Stage 13.3 extends grounded Q&A from a single retrieval pass into an auditable query-planning and graph-assisted retrieval pipeline capable of:

1. concept comparison;
2. cross-lecture comparison;
3. relation/path explanation;
4. bounded multi-hop graph retrieval;
5. multi-part question decomposition;
6. explicit classification of cross-lecture variation/conflict;
7. answer/subquestion coverage accounting.

Stage 13.3 must not weaken Stage 13.2 grounding. Query planning and graph traversal may decide **where to look**, but never become evidence for **what is true**.

---

## 2. Non-negotiable invariants inherited from Stage 13.2

### 2.1 Evidence authority

Only citation-eligible lecture evidence selected under the Stage 13.2 final-resolution contract may support factual answer units.

- Stage 13.1 search scores are retrieval signals, not truth scores.
- Query-plan text is non-evidentiary.
- Concept names and graph topology are navigation metadata unless backed by exact relation evidence.
- AI enrichment remains excluded from lecture-grounded answer evidence.
- PRIMARY resources remain consistency/context evidence and do not replace evidence of what was spoken.

### 2.2 Final resolution is authoritative

For every selected lecture membership, Stage 13.3 must reuse Stage 13.2 logic that loads and verifies the exact final verification-resolution artifact.

- `effective_held_section_pks` controls final HOLD eligibility.
- approved `REVISE_CLAIM_TO_EVIDENCE` overrides apply only in the effective Q&A view;
- original atomic claims remain immutable;
- accepted resource warnings remain warnings and are not converted into HOLD.

### 2.3 Citation provenance

Every factual answer unit must resolve to exact stored evidence including, as applicable:

- `lecture_id`
- `graph_run_pk`
- `resolution_run_pk`
- `verification_run_pk`
- `section_pk`
- `claim_pk`
- `evidence_pk`
- relation identifiers for relation-derived assertions
- exact source/excerpt provenance already required by Stage 13.2.

A planner-selected concept, graph node, relation type, or lecture cannot be cited by itself.

### 2.4 Existing Stage 13.1 search protection

`lecturevault search` remains provider-free and wired to the Stage 13.1 read-only bootstrap.

Stage 13.3 must not add to `search`:

- provider calls;
- Q&A history writes;
- schema initialization/migration;
- course upserts;
- query-plan persistence.

---

## 3. Query-planning architecture

Stage 13.3 uses the following logical pipeline:

```text
User question
  -> Stage 13.1 seed retrieval (provider-free)
  -> fast-path eligibility / exact-repeat reuse check
  -> QueryPlanner
  -> RetrievalPlan
  -> deterministic RetrievalExecutor
  -> Stage 13.2-grounded evidence resolution
  -> optional cross-lecture ComparisonAnalyzer
  -> packed subquestion-aware context
  -> grounded answer generation
  -> answer-unit grounding verification
  -> coverage/outcome aggregation
  -> immutable history snapshot
```

### 3.1 Planner is non-evidentiary

The QueryPlanner may classify, decompose, select candidate anchors, or request graph expansion. It may not create a factual premise that can flow into the answer unless that premise is independently retrieved and grounded afterward.

Planner output is therefore never exposed as a citation source.

### 3.2 Seed retrieval comes before provider planning

Stage 13.1 deterministic search runs before any planner provider call.

This preserves two Stage 13.2 properties:

- obviously unrelated questions may still `ABSTAINED` with zero provider calls;
- the planner receives a bounded catalog of corpus-derived candidates rather than unrestricted world-knowledge targets.

### 3.3 Planner modes

The planner has two execution modes:

- `DETERMINISTIC` — used when the question can be safely represented as a single anchored retrieval task without semantic decomposition;
- `STRUCTURED_MODEL` — used only for complex comparison, multi-part, or ambiguous retrieval planning.

A model-backed plan must use strict structured output and deterministic validation. Model planning does not authorize model-generated facts.

---

## 4. Query model

### 4.1 Top-level plan shape

A `RetrievalPlan` contains:

- immutable `plan_version`;
- planner mode and prompt/version identity;
- normalized original question;
- optional explicit lecture filter;
- ordered subquestions;
- exact seed-anchor references selected from the supplied candidate catalog;
- requested retrieval operations;
- maximum graph-hop depth;
- synthesis policy.

### 4.2 Subquestion kinds

Each atomic subquestion has exactly one primary kind:

- `DEFINITION`
- `RELATION`
- `COMPARE_CONCEPTS`
- `COMPARE_LECTURES`
- `EVIDENCE_LOOKUP`
- `OVERVIEW`

`MULTI_PART` is a top-level plan property, not an atomic evidence claim.

### 4.3 Decomposition constraints

- Maximum v1 subquestions: **4**.
- Decomposition must preserve the user's requested scope and modality.
- Planner-generated subquestion wording is retrieval-only and cannot be reused as answer prose.
- The planner may only select anchor IDs supplied in the seed candidate catalog.
- Unknown lecture IDs, graph IDs, concept IDs, relation types, or arbitrary SQL identifiers are rejected.
- An explicit user lecture filter cannot be broadened by the planner.

---

## 5. Deterministic retrieval executor

The model never emits SQL or arbitrary graph traversal instructions. A validated plan is translated into a closed set of executor operations.

Allowed Stage 13.3 retrieval operations:

- `SEARCH_SUBQUESTION`
- `FETCH_SECTION_EVIDENCE`
- `EXPAND_GRAPH`
- `FETCH_RELATION_PROVENANCE`
- `FETCH_ENDPOINT_EVIDENCE`
- `GROUP_BY_LECTURE`

Every operation is logged with its subquestion, input identifiers, hop depth, and result summary.

### 5.1 Hop bound

Stage 13.3 v1 permits at most **2 graph hops**.

A path longer than two edges is not automatically expanded. The system either answers from other grounded evidence or reports insufficient grounded coverage.

### 5.2 Graph-run isolation

Every traversed relation must belong to the exact `graph_run_pk` pinned by the search-corpus membership for that lecture.

No edge from an old/stale graph run may enter the Stage 13.3 context.

### 5.3 Relation-evidence rule

Every relation edge used in an answer or path explanation requires:

```text
knowledge_relation
  -> knowledge_relation_evidence
  -> supported atomic claim
  -> exact CLAIM_SUPPORT evidence
```

A graph edge without this valid chain is navigation-ineligible for a grounded answer.

### 5.4 Endpoint grounding

A graph path alone does not authorize descriptions of its endpoint concepts.

If the final answer explains what an endpoint concept means, the executor must separately fetch citation-eligible claim evidence for that endpoint section.

### 5.5 Cross-lecture traversal

Graph traversal occurs inside each lecture's pinned graph run. Cross-lecture synthesis happens only after lecture-local evidence buckets have been formed.

Stage 13.3 does not create synthetic cross-lecture graph edges.

---

## 6. Cross-lecture comparison contract

Cross-lecture comparison is a separate analytical layer and must never be conflated with Stage 10.3 HOLD.

### 6.1 Variation classes

The allowed classification vocabulary is:

- `NO_MATERIAL_DIFFERENCE` — the compared grounded propositions are materially equivalent for the requested scope;
- `COMPATIBLE_VARIATION` — different level of detail, scope, or formulation without a meaning-changing disagreement;
- `DIFFERENT_EMPHASIS` — lectures emphasize different aspects and should remain separately attributed, but the evidence does not establish a direct contradiction;
- `UNRESOLVED_CONFLICT` — the grounded propositions materially disagree within the same requested scope and the available lecture evidence does not adjudicate the difference.

No generic `CONFLICT` label may erase which propositions and lectures differ.

### 6.2 Comparison evidence

A comparison classification must cite evidence from every side it compares. A model comparison decision is invalid unless every referenced citation ID exists in the packed evidence snapshot.

### 6.3 HOLD remains distinct

`HELD` continues to mean that a relevant section is held by the final verification-resolution state.

A cross-lecture `UNRESOLVED_CONFLICT` discovered between individually READY lecture sections is **not** converted into Stage 10.3 HOLD.

Outcome behavior:

- "How do L01 and L9001 differ?" may be `ANSWERED` by reporting the supported differences with per-lecture citations, even if the variation class is `UNRESOLVED_CONFLICT`.
- "Which explanation is the correct one?" must not be adjudicated from world knowledge. If the corpus cannot adjudicate it and no final-resolution HOLD is the cause, the requested adjudication is `ABSTAINED`.
- If a relevant final-resolution HOLD prevents the requested assertion, the outcome remains `HELD` regardless of comparison classification.

---

## 7. Multi-part coverage contract

Stage 13.3 preserves the Stage 13.2 outcome vocabulary:

- `ANSWERED`
- `HELD`
- `ABSTAINED`

It adds an orthogonal coverage status:

- `COMPLETE`
- `PARTIAL`
- `NONE`

### 7.1 Outcome / coverage semantics

- `ANSWERED + COMPLETE` — all requested subquestions are covered by grounded answer units.
- `ANSWERED + PARTIAL` — at least one requested subquestion is grounded, no final-resolution HOLD is the blocker, and the response explicitly identifies uncovered subquestions.
- `HELD + PARTIAL/NONE` — a relevant final-resolution HOLD blocks full completion; any factual units that are still returned remain individually grounded.
- `ABSTAINED + NONE` — no requested factual unit can be safely answered and no final-resolution HOLD is the reason.

`ABSTAINED` does not contain factual answer units, preserving the Stage 13.2 rule.

### 7.2 Coverage metrics

For completed runs Stage 13.3 records at least:

- `subquestion_count`
- `covered_subquestion_count`
- `subquestion_coverage`
- `factual_answer_unit_count`
- `supported_answer_unit_count`
- `citation_coverage`

For any completed response containing factual units:

```text
supported_answer_unit_count == factual_answer_unit_count
citation_coverage == 1.0
```

Otherwise the run cannot complete successfully.

---

## 8. Answer-generation contract

### 8.1 Subquestion binding

Every answer unit is bound to one or more exact subquestion IDs.

The answer generator receives:

- original question;
- validated retrieval plan;
- subquestion statuses;
- packed evidence grouped by subquestion and lecture;
- comparison assessments when applicable;
- final HOLD metadata.

It does not receive hidden planner reasoning or unrestricted outside context.

### 8.2 Comparison statements

A factual unit asserting a difference or relationship between two lectures/concepts must cite the evidence necessary for both sides of that assertion.

A single-side citation is insufficient for a two-side comparative claim.

### 8.3 Verification

The Stage 13.2 grounding verifier is extended, not bypassed.

Verification must confirm:

1. factual entailment from cited evidence;
2. exact citation membership in the packed context;
3. correct subquestion binding;
4. for comparative units, sufficient citation coverage of all compared sides;
5. no unsupported synthesis across lectures.

Unsupported units enter the existing bounded repair flow. Exhausted repair attempts produce a persisted `FAILED` run, not `ABSTAINED`.

---

## 9. Reuse and cache contract

Stage 13.3 adds planning and retrieval versions to cache identity.

### 9.1 Exact-request early reuse

An exact-repeat request may reuse a prior completed Stage 13.3 run **before** a model planner call when all of the following are identical:

- immutable search-corpus PK;
- normalized question;
- explicit lecture filter;
- Stage 13.3 contract/planner/executor/comparison/answer/verifier versions;
- provider/model/reasoning settings that can affect the stored result.

This preserves zero-provider-call reuse for repeated complex questions.

### 9.2 Final context identity

The completed run also stores a final context hash covering:

- validated plan;
- ordered subquestions;
- executed retrieval steps;
- comparison assessments;
- exact packed evidence snapshots;
- held sections;
- lecture filter.

A copied/reused history row keeps its own run identity and `reused_from_qa_run_pk`, with immutable copies of the plan/evidence/answer snapshots required for independent reconstruction.

---

## 10. Persistence target — schema v21

Schema v21 is additive. Existing Stage 13.2 rows and tables remain valid and are never rewritten in place merely to satisfy Stage 13.3.

Proposed new tables:

### `grounded_qa_plans`
One plan snapshot per Stage 13.3 run, including planner/version identity, planner mode, request-key hash, validated plan JSON, and planner-specific provider accounting.

### `grounded_qa_subquestions`
Ordered atomic subquestions with kind, text, status, coverage state, and exact plan identity.

### `grounded_qa_retrieval_steps`
Auditable deterministic executor steps containing operation type, subquestion, hop depth, pinned graph/run identifiers where applicable, and result metadata.

### `grounded_qa_comparisons`
Cross-lecture/concept assessment rows with the allowed variation class, rationale, and compared scope.

### `grounded_qa_comparison_evidence`
Exact binding from a comparison assessment to stored `grounded_qa_evidence` rows.

### `grounded_qa_answer_unit_subquestions`
Many-to-many binding from existing Stage 13.2 answer-unit rows to Stage 13.3 subquestions.

Existing `grounded_qa_runs`, `grounded_qa_evidence`, and `grounded_qa_answer_units` remain the core immutable Q&A history tables.

---

## 11. Provider and failure accounting

All model calls made for a request count toward the Q&A run's aggregate provider usage:

- planner calls;
- comparison-analyzer calls;
- answer generation;
- grounding verification;
- repair calls.

Planner/comparison subrecords additionally retain their own call/token/cost metadata for audit.

A provider failure after a run has been prepared must produce a persisted `FAILED` Q&A run with the provider usage accumulated up to failure.

No provider error is converted into `HELD` or `ABSTAINED`.

---

## 12. CLI contract

Existing commands remain valid:

```text
lecturevault ask
lecturevault list-qa-runs
lecturevault show-qa-run
```

Stage 13.3 extends `show-qa-run` so a run can be reconstructed without retrieval/provider calls, including:

- plan mode/version;
- subquestions and coverage;
- retrieval-step summary;
- comparison classifications;
- final answer units and citations;
- grounding verdicts;
- reuse lineage;
- provider/cost totals.

The normal `ask` command need not expose internal planning prose. An optional diagnostic plan view may expose only the validated structured plan, never hidden model reasoning.

---

## 13. Required acceptance scenarios

Stage 13.3 is not complete until at least the following Windows/Python 3.11 scenarios pass.

### A. Stage 13.2 regression — simple definition

Question:

```text
잔차가 뭐야?
```

Requirements:

- preserves a grounded `ANSWERED` result;
- no unnecessary graph expansion;
- citation provenance remains exact;
- repeated identical request can reuse with zero provider calls.

### B. Cross-lecture comparison

Question:

```text
L01과 L9001에서는 잔차를 어떻게 다르게 설명했어?
```

Requirements:

- evidence is grouped by exact lecture;
- answer keeps L01 and L9001 attribution separate;
- difference is not silently merged into one definition;
- comparison assessment is persisted;
- factual comparison units cite both lecture sides.

Expected semantic direction for the current fixture is `DIFFERENT_EMPHASIS` unless the grounded evidence snapshot materially changes.

### C. Concept comparison

Question:

```text
추세와 계절성의 차이를 설명해줘.
```

Requirements:

- both concepts receive independent grounded evidence;
- comparison statements cite both sides;
- no unsupported textbook distinction is added.

### D. Two-hop path explanation

Question:

```text
Apple Stock Decomposition과 Anomaly Detection은 강의 지식 그래프에서 어떻게 연결돼?
```

Requirements:

- path is bounded to the pinned graph run;
- expected fixture path may use `Apple Stock Decomposition -> Time Series Decomposition -> Anomaly Detection` only if both exact edges and their relation evidence validate;
- both edges preserve exact relation/claim/evidence provenance;
- stale historical graph edges cannot appear.

### E. Multi-part question

Question example:

```text
추세와 계절성의 차이를 설명하고, 각각 시계열 구성 요소로서 어떻게 설명됐는지도 알려줘.
```

Requirements:

- decomposes into bounded atomic subquestions;
- records subquestion coverage;
- every factual unit maps to subquestion(s) and exact citations.

### F. Final-resolution HOLD regression

The existing Time Series Forecasting HOLD scenario must remain `HELD` for the same final-resolution reason. Query planning or graph expansion cannot route around the HOLD using neighboring READY sections.

### G. Outside-corpus abstention

Question:

```text
프랑스의 수도는 어디야?
```

Requirements:

- `ABSTAINED`;
- zero provider calls when seed retrieval yields no citation-eligible evidence/HOLD;
- no outside knowledge added.

### H. Exact-repeat reuse

Repeat a completed complex comparison question.

Requirements:

- new history row;
- `reused=true`;
- exact `reused_from_qa_run_pk`;
- zero planner/comparison/answer/verifier provider calls;
- plan/evidence/comparison/answer snapshots reconstruct identically.

### I. Graph-run isolation regression

Inject or preserve an older graph run containing a stale relation. Stage 13.3 must use only the graph run pinned in the selected search-corpus membership.

### J. v20 -> v21 migration

Migration must preserve byte-for-value Stage 13.2 Q&A history, Stage 13.1 search-corpus memberships, verification-resolution lineage, and knowledge graph records while adding Stage 13.3 tables/indexes.

---

## 14. Explicit non-goals for Stage 13.3

The following remain outside Stage 13.3:

- semantic/vector embedding retrieval;
- external/web knowledge augmentation;
- free-form conversational memory across separate questions;
- GUI chat surface;
- Obsidian Q&A publication;
- flashcard/quiz/study-plan generation;
- automatic concept semantic merge;
- unbounded graph traversal;
- adjudicating which lecture is scientifically correct using outside knowledge.

These can be added later without weakening the grounded provenance contract.

---

## 15. Implementation sequence

Implementation should proceed in bounded sub-stages:

### Stage 13.3.1 — Query plan foundation

- schema v21 additive migration;
- query-plan/subquestion models and persistence;
- deterministic fast path;
- structured planner with closed candidate IDs;
- request-key early reuse;
- no multi-hop answer behavior yet beyond existing Stage 13.2 fallback.

### Stage 13.3.2 — Multi-hop retrieval executor

- deterministic operation executor;
- <=2 hop graph traversal;
- exact relation provenance validation;
- endpoint evidence fetch;
- graph-run isolation tests.

### Stage 13.3.3 — Cross-lecture comparison and coverage

- comparison analyzer and four-class variation vocabulary;
- comparison-evidence binding;
- subquestion-aware answer generation/verification;
- COMPLETE/PARTIAL/NONE coverage;
- CLI/history reconstruction hardening;
- live acceptance scenarios.

Each sub-stage must retain full Stage 13.2 regression coverage. No later sub-stage may retroactively mutate historical Stage 13.2 runs.
