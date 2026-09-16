# Stage 7.1 Audit — Contract + Schema Foundation

## Package / schema

- package: `0.12.0`
- SQLite schema: `7`
- Stage 7 detector: not implemented in this increment
- Stage 7 LLM resolver: not implemented in this increment
- audio re-STT: not implemented / not invoked

## New normalized persistence

- `transcript_ambiguities`
- `ambiguity_candidates`
- `ambiguity_evidence`
- `ambiguity_resolutions`
- `golden_transcript_versions`
- `golden_transcript_resolution_links`

The pre-existing legacy `ambiguities` table remains untouched for backward compatibility. Stage 7 code uses the new normalized tables.

## Integrity contracts covered by tests

- RAW first write succeeds;
- exact RAW rewrite is idempotent and preserves `segment_pk`;
- changed RAW rewrite is rejected;
- ambiguity span must exactly match RAW text;
- Stage 7 ambiguities must reference RAW segments;
- `LLM_UNVERIFIED` cannot be auto-resolution eligible;
- `AUTO_RESOLVED` requires a verified eligible candidate and explicit auto gate;
- `REVIEW_REQUIRED` / `UNRESOLVED` preserve RAW text;
- resolution decisions append history instead of replacing earlier rows;
- `UNCLEAR` marker can be evidence but does not create a resolution;
- overlay helper applies only `AUTO_RESOLVED` / `MANUALLY_ACCEPTED`;
- Golden lineage accepts only applied resolution states;
- exact Golden snapshot registration is idempotent;
- no prior Golden version is overwritten.

## Assistant-side verification

Fresh Stage 6.3 tree + Stage 7.1 changes:

```text
162 passed, 1 skipped
```

The single skipped module is the PySide6 GUI test module because PySide6 is unavailable in the assistant Linux environment. The Stage 6.3 Windows baseline was 155 passed, so Stage 7.1 is expected to produce 165 passed on the user's Windows environment.

## Gate

Do not mark Stage 7 complete. Stage 7.1 is only the contract/schema foundation.

Next increment after Windows acceptance: Stage 7.2 deterministic technical-term ambiguity detection and verified candidate generation.
