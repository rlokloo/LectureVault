# Stage 7.3 Batched Ambiguity Resolver Audit — 0.30.3

## Incident reproduced

A real `TSDA-2026F-20260915-L02` run reached `AMBIGUITY_RESOLUTION`, received HTTP 200 from the provider, but strict validation rejected the structured response because 26 detected ambiguities were omitted. RAW transcript and Stage 3/4 artifacts remained valid.

## Root cause

The resolver submitted every current ambiguity in one structured request and required a complete decision set. Large responses could satisfy the JSON schema while still returning fewer array items than the input ambiguity set.

## Fix contract

1. Partition the ambiguity list deterministically into bounded batches.
2. Preserve closed-evidence and strict candidate validation for every batch.
3. Retry only a batch that fails output/completeness validation.
4. Cache each validated batch independently.
5. Persist no ambiguity resolution until all batches succeed.
6. Revalidate the merged full decision set before persistence.
7. Count every provider attempt in pipeline audit/cost usage fields available to the resolver report.
8. Keep RAW transcript immutable and do not invoke STT from Stage 7.3.

## Regression coverage

Added regression coverage verifies:

- 7 ambiguities split into three batches with one incomplete middle batch;
- only that incomplete batch is retried;
- aggregate token/provider-call accounting includes the retry;
- a second invocation is zero-call because all valid batches are cached;
- a later-batch failure persists no resolution rows;
- after that failure, a retry reuses the earlier validated batch and calls only the previously failed batch;
- Stage 7.7 code-identifier gates and Stage 12.1 pipeline accounting remain intact.

SQLite schema remains v22.
