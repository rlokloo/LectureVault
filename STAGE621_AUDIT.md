# Stage 6.2.1 Audit — Semantic Precision Gate

## Motivation

Production Stage 6.2 successfully improved same-evidence canonicalization and rejected many future
course topics, but it remained too recall-oriented. LOW candidates could still fill the fixed top-40,
and some conceptually related COURSE_CONTEXT/assignment terms were labeled MEDIUM.

Observed production examples included assignment-only `Python function`, later-topic `Growth Curve
Models`, and overview-only `Smoothing` entering the final 40. These are used as calibration evidence,
not as hard-coded blacklists.

## Changes

1. Replaced the broad relevance prompt with a conservative current-lecture prompt.
2. Explicitly defines evidence roles and disallows MEDIUM based on conceptual relatedness alone.
3. Uses LOW for peripheral/overview/list/assignment/tooling/weak-support terms.
4. Uses REJECT for future/past/unrelated course context.
5. Adds uncertainty rule: MEDIUM vs LOW -> LOW; HIGH vs MEDIUM -> MEDIUM.
6. Separates same-concept canonicalization from relevance.
7. Moves the policy prompt into the Responses API `instructions` field.
8. Gates LOW and REJECT before final selection; only HIGH/MEDIUM can be emitted.
9. Keeps `limit` as a maximum, enabling variable-length keyword output.
10. Retains deterministic passthrough only for candidates omitted from a valid structured response.

## Deterministic contracts retained

- immutable resource/version provenance
- PRIMARY bindings
- quality/acronym gate
- transcript exact/overlap features
- same-concept merge provenance guard
- fail-soft fallback when semantic routing is not strict
- local content-addressed semantic cache

## Verification

Assistant-side full regression:
- 147 passed
- 1 skipped (PySide6 unavailable in Linux verification environment)
- 0 failed

New/updated tests verify:
- precision prompt is carried in `instructions`, not mixed into user JSON
- prompt contains explicit conservative uncertainty and non-emitting LOW policy
- LOW cannot be emitted even when below selection limit
- selection count can end below the requested maximum
- REJECT remains non-emitting
- semantic emission policy is audited as `HIGH_MEDIUM_ONLY`
- unrelated LOW canonical merge attempts cannot pull a term back into the selected set

Production semantic quality remains pending the user's Stage 6.2.1 L01 API acceptance run.
