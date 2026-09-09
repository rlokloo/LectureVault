# LectureVault Stage 1 Audit — Recorder Core

## Scope

Stage 1 implements the recorder core only. GUI, audio-quality analysis, VAD,
STT, and Obsidian rendering remain out of scope.

Implemented:

- microphone/input-device enumeration
- default or explicit device selection
- 48 kHz preference with device-native fallback
- mono PCM16 WAV recording
- bounded realtime callback queue + separate WAV writer thread
- pause/resume without adding paused wall-clock time to audio timestamps
- IMPORTANT / UNCLEAR / EXAM markers
- safe `.part.wav` handling and atomic publication of completed master WAV
- immutable-master overwrite refusal
- failed partial recording preservation under `data/audio/temp/`
- SHA-256, duration, sample rate, channels, size registration
- `recordings`, `markers`, and `artifacts` persistence
- CREATED → RECORDING → RECORDED job transitions
- FAILED_RECORDING + explicit retry support
- CLI device listing, recording, and status inspection

## Stage 1 automated acceptance checks

Run:

```bash
pytest
```

The Stage 0 tests must remain green, and Stage 1 tests must validate:

1. input-only device filtering and native sample-rate fallback
2. pause/resume semantics
3. safe WAV finalization and hashing
4. recording/artifact/marker persistence
5. end-to-end recorder service state transition with a synthetic input stream

## Hardware acceptance test

Hardware cannot be validated by unit tests. On the target Windows laptop:

```bash
lecturevault list-input-devices
```

Then use an existing CREATED lecture, for example the Stage 0 smoke-test lecture:

```bash
lecturevault record \
  --lecture-id TSDA-2026F-20260909-L04 \
  --device default \
  --duration 10
```

Expected final state:

```text
job_state=RECORDED
```

Inspect:

```bash
lecturevault show-lecture \
  --lecture-id TSDA-2026F-20260909-L04
```

For marker and pause/resume testing, create another lecture and run without
`--duration`:

```bash
lecturevault record \
  --lecture-id <LECTURE_ID> \
  --device default
```

Interactive commands:

```text
p = pause
r = resume
i = IMPORTANT marker
u = UNCLEAR marker
e = EXAM marker
s = stop + finalize
```

### Stage 1 PASS gate

Stage 1 is PASS only when:

- all automated tests pass;
- the laptop microphone is listed;
- a 10-second hardware smoke recording finalizes as RECORDED;
- the WAV can be played and contains understandable microphone audio;
- one longer interactive test confirms pause/resume and all three marker types;
- no completed master audio is silently overwritten.

A 10+ minute stability recording is recommended before Stage 2 GUI work, but it
may be performed after the short smoke test if convenient.
