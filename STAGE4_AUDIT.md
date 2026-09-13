# Stage 4 Audit — Multilingual GPT-Transcribe

## Scope

Stage 4 adds cloud file transcription only. It does **not** add ambiguity resolution, resource ingestion, normalization, note generation, or Obsidian rendering.

## Implemented

- `STTBackend` abstraction.
- OpenAI `gpt-transcribe` backend.
- English/Korean expected-language hints and mixed-language handling.
- Optional keyword hints.
- Bilingual/free-form course context.
- `verbose_json` with segment timestamps.
- Mapping of model segment timestamps back to immutable master-WAV time using Stage 3 chunk offsets.
- Chunk-level fallback when model segment timestamps are absent.
- Conservative exact overlap merge for overlapping Stage 3 chunks.
- Raw transcript JSON and human-readable text artifacts.
- RAW transcript rows persisted to SQLite.
- Per-chunk model-run audit rows.
- Per-chunk estimated cost rows.
- Chunk cache and retry/resume.
- Idempotent final transcript reuse.
- `TRANSCRIBING -> TRANSCRIBED` / `FAILED_STT` state handling.
- CLI commands `transcribe` and `show-transcript`.

## Reliability rules

- No translation is performed at STT time.
- Model-returned timestamps are preserved and offset to master-WAV time.
- No word timestamp is fabricated.
- If timestamps are missing, the Stage 3 chunk range is explicitly used as fallback.
- Raw per-chunk API output is preserved before any conservative merged view.
- Approximate overlap text is not silently deleted.
- A failed later chunk does not cause already successful chunks to be billed/transcribed again on retry.

## Automated verification

Development environment result:

```text
31 passed, 1 skipped
```

The skip is the existing PySide6 GUI import test because PySide6 is unavailable in the isolated build environment. On the user's established Windows environment with PySide6 installed, expected result is:

```text
32 passed
```

## Hardware / live API acceptance still required

Stage 4 is not tagged PASS until a real `gpt-transcribe` request succeeds on a short real LectureVault recording and the user verifies:

1. Transcript content is audible-source-consistent.
2. English is preserved as English.
3. Korean is preserved as Korean.
4. Mixed English/Korean is not translated into one language.
5. Segment timestamps approximately match playback positions.
6. Second identical run returns `reused=true`.
7. API key is absent from Git and logs.
