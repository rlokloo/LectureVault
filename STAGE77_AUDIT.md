# Stage 7.7 Audit — PRIMARY Notebook CODE_IDENTIFIER Support

## Scope

Stage 7.7 extends Stage 7 with a second, separately gated ambiguity family for narrow uppercase code identifiers. The motivating benchmark evidence is L01 C0004, where the human-verified Gold Reference v2 contains `AAPL` twice while immutable RAW and Canonical v1 contain `ADL` twice.

## Contract

- RAW transcript remains immutable.
- Candidate authority is restricted to exact case-sensitive surfaces in currently bound PRIMARY `NOTEBOOK_CODE` blocks.
- COURSE_CONTEXT or unbound resources cannot authorize a CODE_IDENTIFIER candidate.
- A related notebook block or lowercase variable alone cannot authorize AUTO; the selected candidate must still exist exactly in the referenced PRIMARY code block at resolution time.
- Exact candidate occurrences in RAW are protected, not rewritten.
- Detection requires code-like RAW shape, bounded edit distance, strong notebook/transcript context overlap, and deterministic candidate separation.
- Storage stays schema-v8 compatible: the existing `ambiguity_type=ACRONYM` slot is retained internally while `ambiguity_family=CODE_IDENTIFIER` and a dedicated detection method expose product semantics.
- The LLM is only a semantic judge. It cannot invent an AUTO candidate. `LLM_UNVERIFIED` remains non-AUTO.
- CODE_IDENTIFIER AUTO additionally requires rank-1 PRIMARY candidate, exact notebook-code provenance, high deterministic detection/context/final scores, sufficient margin, semantic `SUPPORTED_CORRECTION`, `STRONG` current-lecture support, and very high confidence.
- Failure of any AUTO gate preserves RAW through REVIEW_REQUIRED/UNRESOLVED.
- Stage 7.7 v1 intentionally supports only strict uppercase/ticker/acronym-like notebook identifiers. General Python variable/function names are out of scope.

## Versions

- package: `0.13.0`
- schema: `8` (unchanged)
- code identifier extractor: `stage77-code-identifiers-v1`
- detector: `stage77-detector-v4`
- generator: `stage77-candidates-v4`
- resolver: `stage77-resolver-v2`
- policy: `stage77-code-aware-v2`
- prompt: `stage77-semantic-resolution-v2`
- resolution cache schema: `stage77-resolution-cache-v2`

## Verification

Focused Stage 7.7 regression covers:

1. only bound PRIMARY notebook code enters the identifier universe;
2. repeated `ADL -> AAPL` corruption detection;
3. exact `AAPL` RAW protection;
4. weak-context rejection;
5. unbound notebook exclusion;
6. semantic STRONG/high-confidence AUTO path and RAW immutability;
7. AUTO rejection when notebook-code provenance is no longer valid;
8. context disambiguation against a lexically closer unrelated `ADF` identifier;
9. AUTO rejection when the referenced NOTEBOOK_CODE block no longer contains exact `AAPL` even though related lowercase context remains;
10. review queue exposes `CODE_IDENTIFIER` family while preserving schema-v8 storage type compatibility;
11. AUTO authority is revoked if the supporting resource is no longer a current PRIMARY binding at resolution time.

Assistant Linux verification after hardening: `271 passed, 1 skipped`; the skip is the existing PySide6 GUI module unavailable in the Linux container. Windows pytest remains authoritative.
