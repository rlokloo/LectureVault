# Apply Stage 12.1 Hotfix 1

This hotfix corrects two Stage 12.1 production-acceptance issues without changing the package or schema version.

- Historical Stage 8 claim extraction speaker provenance is recovered from the latest completed claim run for the same Canonical Transcript and forwarded to the existing claim processor. This allows the processor's normal input-hash reuse contract to reproduce historical `speaker_role` / `speaker_label` identity instead of silently substituting `UNKNOWN`.
- A zero-ambiguity Stage 7.3 report no longer counts one provider call merely because `cache_hit=false`; no semantic request exists in that branch.

Baseline remains LectureVault 0.19.0 / SQLite schema v18.

Do not delete the failed pipeline run or the PREPARED claim run created by the pre-hotfix acceptance attempt. They are preserved history.
