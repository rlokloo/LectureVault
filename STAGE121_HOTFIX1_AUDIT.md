# Stage 12.1 Hotfix 1 Audit

Production symptom:

- L01 reused the fixed Canonical Transcript but Stage 12.1 entered a new Atomic Claim extraction and stopped at missing `OPENAI_API_KEY`.
- The failed attempt created a distinct PREPARED claim run with a new input hash.
- `show-pipeline` also reported one ambiguity-resolution provider call while the step was reused with zero current ambiguities.

Root cause:

1. Stage 8 claim extraction includes `speaker_role` and `speaker_label` in its immutable input identity. Historical L01 extraction used `TA` / `Lab TA`; the Stage 12.1 executor omitted these arguments, producing `UNKNOWN` / empty label and therefore a different input hash despite an identical Canonical Transcript.
2. Stage 12.1 converted `cache_hit=false` directly into one provider call for ambiguity resolution. For the zero-ambiguity fast path there is no cache lookup and no provider request, so this over-counted the run.

Fix:

- Added repository listing of claim extraction runs scoped by lecture and optional Canonical Transcript.
- The executor recovers one unambiguous speaker role/label pair from the latest completed claim run over the selected Canonical and forwards it to the existing `AtomicClaimExtractionProcessor`. The processor still recomputes the complete current input hash; no forced reuse is introduced.
- Zero-ambiguity resolution now records provider-call count zero.
- Added regression tests for both cases.

Validation in assistant container:

- Stage 12.1 tests: 10 passed.
- Stage 11 + Stage 12.1 focused suite: 35 passed.
- 380 tests collected total; all test-file chunks passed after the monolithic suite exceeded the container time limit.
