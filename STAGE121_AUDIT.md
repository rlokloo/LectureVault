# Stage 12.1 Audit

Implemented:

- additive schema v18 tables `pipeline_runs` and `pipeline_step_runs`;
- immutable per-invocation run history and per-step attempts;
- persisted output PK/hash/metadata, reuse, provider-call, review/block/failure state;
- headless `PipelineOrchestrator` with direct adapters to existing stage processors;
- `run-pipeline`, `resume-pipeline`, `show-pipeline` CLI commands;
- review gates for transcript ambiguities and unresolved verification-resolution proposals;
- same-run resume after review/failure without replaying completed steps;
- `READY_WITH_HELD_SECTIONS` completes as a non-failure status;
- full final `HOLD` blocks downstream publication;
- `--no-publish` and `--stop-after` controls;
- Stage 3 manifest and Stage 4 transcript source-identity validation before reuse;
- v17 -> v18 additive migration regression coverage.

Not included in Stage 12.1:

- Recorder GUI orchestration;
- review console/audio playback/preview UI (Stage 12.2);
- Search/Q&A, Notion, cloud deployment;
- semantic graph redesign;
- destructive force-rebuild behavior.

Validation in the assistant container:

- Stage 12.1 focused tests: 8 passed;
- Stage 11 + Stage 12.1 focused regression set: 33 passed;
- all existing test files were executed in bounded chunks because a monolithic run exceeded the container time limit; no failures were observed across the complete file set.

The final authority remains the user's Windows/Python 3.11 environment after applying the overlay.
