# Stage 6.1.2 Context-aware PRIMARY Routing audit

## Trigger

Production acceptance with two real L01 PRIMARY resources showed that the Stage 6.1.1 v3 router treated resource membership as a hard tier before transcript/query relevance. This was mechanically correct under the old policy but semantically too strong: an overview/list term in a selected deck could outrank a transcript-exact lecture term.

## New routing priority tuple

`KeywordSelection.priority_tier` is now four integers:

1. `context_level`: 2 exact, 1 token overlap, 0 none
2. `context_strength_milli`: 1000 exact; 1..999 overlap strength
3. `primary_tiebreak`: 1 when supported by a bound PRIMARY resource
4. `filename_week`: 1 when the filename/week heuristic matches

Sorting remains lexicographic on this tuple, then selection score, base score, canonical term, and term PK.

Consequences:

- any exact context match outranks any overlap or no-context term;
- stronger overlap outranks weaker overlap even when the weaker term is PRIMARY;
- for equal context strength, PRIMARY wins;
- when both terms have no context, PRIMARY wins over a pure filename/week heuristic;
- a PRIMARY-only term can never outrank a term with transcript/query context.

## Bounded PRIMARY bonuses

PRIMARY remains a useful score signal without dominating hard routing:

- exact context: +6.0
- overlap context: +4.0
- resource-only: +2.0
- each additional independently bound PRIMARY content hash: +0.5, capped at +1.5 extra

Reasons now include:

- `primary_resource=N`
- `primary_context=exact|overlap|resource_only`
- `primary_bonus=X.XX`

Identical-content provenance handling and pinned-version behavior are retained.

## Audit version

- package: `0.10.4`
- routing policy: `stage612-context-primary-v1`
- audit schema: `stage612-routing-audit-v1`
- extractor remains: `stage611-v3`
- quality policy remains: `stage611-quality-v3`

The lexicon extraction artifact is intentionally unchanged; this is a routing-only release.

## Regression coverage added/changed

Regression tests now assert that:

- transcript-exact `Least Squares` outranks PRIMARY-only `Hidden Markov models`;
- PRIMARY exact remains the tie-break against non-PRIMARY exact context, even with a much larger corpus score on the latter;
- stronger non-PRIMARY overlap outranks weaker PRIMARY overlap (`Time series regression` vs `Box Jenkins time series method` synthetic case);
- pinned old versions / same-hash copies preserve PRIMARY identity without reverting to the old hard-first policy;
- generic assignment week suppression still uses the updated four-component priority tuple;
- CLI prints `routing_policy_version`.

## Assistant-side regression result

Environment available to the assistant lacks PySide6 and is not the authoritative Windows runtime.

Result:

- 140 passed
- 1 skipped (`tests/test_recorder_gui.py`, PySide6 unavailable)
- 0 failed

A replay of the real L01 PRIMARY-on audit under the new policy placed all transcript-exact terms before overlap/resource-only PRIMARY terms. In that replay, `Least Squares` moved ahead of `Box-Jenkins time series method`, while `Hidden Markov models` fell to the bottom of the top-40 boundary rather than leapfrogging lecture-context terms. This replay is diagnostic only; the real Windows production rerun is authoritative.
