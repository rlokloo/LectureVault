# LectureVault Stage 3 Audit — Audio Processing

Stage 3 implements the deterministic audio-processing layer between the immutable master WAV and Stage 4 STT.

## Scope

Implemented:

- master WAV validation against SQLite metadata and SHA-256
- PCM16/mono/sample-rate/duration integrity checks
- streaming audio-quality analysis
- quality status: `PASS`, `PASS_WITH_WARNING`, `FAIL`
- adaptive-energy VAD baseline
- speech interval extraction with short-gap bridging and padding
- overlap-aware chunk plan
- conservative chunk byte cap
- optional WAV chunk materialization
- atomic `audio_processing_manifest.json`
- manifest artifact registration
- `RECORDED -> AUDIO_VALIDATING -> AUDIO_VALIDATED` state transitions
- `FAILED_AUDIO` failure handling and explicit retry
- idempotent reuse after successful processing
- GUI automatic Stage 3 processing in a QThread
- `lecturevault process-audio` CLI
- recording quality status surfaced by `show-lecture`

Not implemented in Stage 3:

- GPT-Transcribe
- local ASR
- transcript merging
- semantic ambiguity resolution
- course resource retrieval

## Reliability contract

The master WAV is never modified. Generated chunks live under:

`data/audio/processing/<lecture_id>/chunks/`

The manifest contains source-time offsets so later STT output can be mapped back to the original master audio timeline.

## VAD note

Stage 3 intentionally uses an adaptive-energy VAD baseline rather than a Torch/model-based VAD. It is deterministic, light-weight, and sufficient for validating the Stage 3 contract. A model-based VAD can later be benchmarked behind the same conceptual boundary.

## Automated verification

Development environment result:

- 20 passed
- 1 skipped (`PySide6` unavailable in the build container)

Expected user environment result after the Stage 3 dependency update:

- 21 passed

## Stage 3 hardware acceptance

Use an existing real recording in `RECORDED`, for example L08:

```bash
lecturevault process-audio \
  --lecture-id TSDA-2026F-20260909-L08
```

Required checks:

1. `job_state=AUDIO_VALIDATED`
2. `quality_status` is `PASS` or `PASS_WITH_WARNING`
3. non-zero `speech_ratio`
4. at least one speech interval
5. at least one chunk
6. processing manifest exists
7. chunk WAV(s) are readable
8. master WAV SHA-256 is unchanged
9. rerunning the same command returns `reused=true`
10. `pytest -ra` passes

Only after these checks should `stage3-pass` be tagged.
