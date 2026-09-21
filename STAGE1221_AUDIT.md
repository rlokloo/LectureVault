# Stage 12.2.1 Audit — Review Console Foundation

Implemented:

- standalone `lecturevault review-console` command; existing `lecturevault gui` Recorder remains separate;
- shared `pipeline.factory.create_default_pipeline_executor()` for CLI/UI orchestration;
- read-only Review Console startup with no schema initialization, course upsert, or Vault write;
- repository `list_lectures()` read API;
- Review Console service layer and DTOs;
- lecture selector and pipeline-run selector;
- persisted 15-step pipeline status table (status/reuse/attempt/API-call/output identity);
- explicit Start/Resume pipeline operations on a background `QThread`;
- current-detector transcript ambiguity queue;
- candidate accept, custom-text accept, and RAW-preserving reject actions through `TranscriptReviewService`;
- master-audio player with segment-range seek/play and explicit chunk-level provenance warning;
- Qt offscreen smoke coverage when PySide6 is available;
- service-level regression proving manual review does not mutate immutable RAW transcript rows;
- package version `0.20.0`; schema remains v18.

Deferred by design:

- Verification-resolution UI (Stage 12.2.2);
- side-effect-free publication preview / active-vs-historical publication UI (Stage 12.2.3);
- waveform/spectrogram rendering;
- Recorder-window integration beyond keeping the existing GUI intact.

Assistant-container limitation:

PySide6 is not installed and internet access is disabled, so Qt-specific tests are collected but skipped in the assistant container. The final Qt authority is the user's Windows/Python 3.11 environment where PySide6 is already part of LectureVault's dependencies.
