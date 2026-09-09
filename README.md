# LectureVault — Stage 1 Recorder Core

Stage 1 extends the Stage 0 foundation with a real Windows microphone recording
engine. The GUI is deliberately deferred to Stage 2 so the recorder can be
validated independently first.

## Runtime baseline

- Windows
- Git Bash
- Python 3.11
- SQLite
- `sounddevice` / PortAudio for microphone input
- mono PCM16 WAV as the immutable Stage 1 master audio

## Setup in Git Bash

```bash
py -3.11 -m venv .venv
source .venv/Scripts/activate

python -m pip install --upgrade pip
pip install -e ".[dev]"
```

If upgrading an existing Stage 0 working directory, activate its `.venv` and run
`pip install -e ".[dev]"` again so the Stage 1 audio dependency is installed.

## Automated tests

```bash
pytest
```

## Initialize

```bash
lecturevault init
```

## List input devices

```bash
lecturevault list-input-devices
```

A `*` in the `DEFAULT` column marks the default input device.

## Short microphone smoke test

Stage 0 already created this test lecture in the original workspace:

```text
TSDA-2026F-20260909-L04
```

If the Stage 1 folder uses a new empty database, create it again first:

```bash
lecturevault create-lecture \
  --course TSDA \
  --term 2026F \
  --sequence 4 \
  --date 2026-09-09
```

Then record 10 seconds:

```bash
lecturevault record \
  --lecture-id TSDA-2026F-20260909-L04 \
  --device default \
  --duration 10
```

Expected terminal output includes:

```text
format=WAV/PCM16
recording_path=...
duration_sec=...
sha256=...
job_state=RECORDED
```

Inspect the persisted state:

```bash
lecturevault show-lecture \
  --lecture-id TSDA-2026F-20260909-L04
```

The master WAV is stored under:

```text
data/audio/master/
```

## Interactive recorder test

Use a fresh lecture whose job is still `CREATED`:

```bash
lecturevault record \
  --lecture-id <LECTURE_ID> \
  --device default
```

Commands while recording:

```text
p  pause
r  resume
i  IMPORTANT marker
u  UNCLEAR marker
e  EXAM marker
s  stop and safely finalize
```

Marker timestamps are based on captured audio position, not wall-clock time, so
paused time is excluded.

## Why Stage 1 uses WAV

Stage 1 prioritizes recording integrity and deterministic validation. Completed
PCM16 WAV files are kept as immutable source/master audio. Stage 3 may generate
compressed AAC/M4A processing or archival derivatives, but it must not destroy
or silently replace this source recording.

## Out of scope until later stages

- Stage 2: PySide6 GUI recorder
- Stage 3: audio quality gate, VAD, chunking
- Stage 4: GPT-Transcribe
- later: ambiguity resolver, grounded generation, verification, Obsidian
