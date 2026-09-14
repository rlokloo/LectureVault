# Stage 6.2.3 audit

## Policy versions

- package: `0.11.4`
- hybrid routing: `stage623-hybrid-semantic-v4`
- semantic policy: `stage623-llm-semantic-v4`
- prompt: `stage623-semantic-v4`
- semantic audit schema: `stage623-routing-audit-v1`
- semantic cache schema: `stage623-semantic-cache-v1`

## Prompt changes

The semantic prompt now defines a closed-evidence-world contract. The model is explicitly prohibited from promoting candidates using unstated domain knowledge, standard synonyms, conventional acronyms, estimators, implementations, mathematical foundations, or textbook consequences.

Each candidate receives `deterministic.evidence_scope` with:

- `transcript_query_signal`: `EXACT`, `OVERLAP`, or `NONE`
- `primary_support`: `PRESENT` or `NONE`
- `primary_support_count`
- `course_context_only`
- `current_lecture_evidence_present`

`course_context_only=true` is a hard epistemic ceiling: the candidate must be LOW/REJECT and is non-emitting under semantic routing.

## Deterministic safety invariant

If an LLM nevertheless returns HIGH/MEDIUM for a course-context-only candidate, LectureVault demotes it to LOW and records:

- `semantic.model_relevance`
- `semantic.model_reason`
- `semantic.evidence_ceiling_applied=true`
- warning `llm_relevance_demoted_by_course_context_evidence_ceiling`
- gate `EVIDENCE_CEILING_COURSE_CONTEXT_ONLY`

If a semantic decision is missing or outside the semantic budget, a course-context-only candidate also remains non-emitting. Candidates with transcript/query or PRIMARY evidence retain deterministic fallback behavior.

## Regression verification

Assistant-side full suite on the Stage 6.2.3 tree:

- `151 passed`
- `1 skipped` because PySide6 is absent in the Linux verification environment
- `0 failed`

New regressions verify both directions:

1. course-context-only MEDIUM is demoted/non-emitting;
2. transcript-supported MEDIUM without PRIMARY remains selectable.
