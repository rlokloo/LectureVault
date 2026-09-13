# LectureVault

LectureVault is a local-first bilingual AI lecture knowledge management system.
The current implementation baseline is **Stage 3.5 / package version 0.5.0**.

Implemented:

- Stage 0: configuration, SQLite, lecture identity, job state machine;
- Stage 1: Windows microphone recorder core and Lecture Markers;
- Stage 2: PySide6 Recorder GUI and microphone preflight;
- Stage 3: deterministic audio validation, quality analysis, VAD and chunking;
- Stage 3.5: existing audio import, immutable source preservation, canonical WAV
  normalization, duplicate detection and optional automatic Stage 3 processing.

## Runtime baseline

- Windows
- Git Bash
- Python 3.11
- SQLite
- Obsidian integration: later stage
- initial AI/STT integration: Stage 4+

## Setup / update

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest -ra
```

## Initialize

```bash
lecturevault init
```

## Recorder GUI

```bash
lecturevault gui
```

## Import an existing recording

```bash
lecturevault import-audio \
  --file "/path/to/recording.m4a" \
  --course TSDA \
  --term 2026F \
  --sequence 1 \
  --date 2026-09-03
```

The original file is left untouched. LectureVault stores an immutable source
copy and a normalized PCM16/mono/48 kHz WAV master, then runs Stage 3 by default.

See `APPLY_STAGE35.md` and `STAGE35_AUDIT.md` for the exact contract and test
procedure.

## Stage 4 — Multilingual GPT-Transcribe

Stage 4 adds explicit, post-recording cloud STT through OpenAI `gpt-transcribe`. It preserves English/Korean code-switching, stores raw chunk responses and timestamped segments, maps timestamps to the immutable master WAV, records estimated per-chunk API cost, and caches successful chunks for retry/resume. Paid STT is **not** triggered automatically from the GUI in this stage; use `lecturevault transcribe --lecture-id ...` explicitly.
