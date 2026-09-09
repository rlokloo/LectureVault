# LectureVault Stage 2 Audit

## Stage

Stage 2 — GUI Recorder + Device Preflight

Package version: `0.3.0`

## Scope

Stage 2 adds a PySide6 desktop recorder UI on top of the frozen Stage 1 recorder core and fixes the device-selection weakness discovered during real Windows hardware testing.

Implemented:

- PySide6 GUI recorder
- course/date/lecture-sequence selection
- automatic next lecture sequence
- real PortAudio stream preflight
- usable-device filtering
- recommended-device ranking (WASAPI preferred on Windows when appropriate)
- fallback when PortAudio reports no default input device
- live recording timer based on captured WAV frames
- approximate input-level meter
- pause/resume
- IMPORTANT / UNCLEAR / EXAM marker buttons
- safe Stop & Save
- safe window-close behavior while recording
- controller layer separating GUI from recorder/database internals
- CLI `probe-input-devices`
- CLI `gui`
- package version single-source cleanup (`pyproject.toml` metadata)

Not implemented in Stage 2:

- VAD
- audio quality scoring
- chunking
- STT
- automatic downstream processing after recording
- Obsidian note generation

The GUI displays the future auto-processing option but keeps it disabled until the downstream pipeline exists.

## Device preflight contract

A device is not considered usable merely because it appears in PortAudio enumeration.

LectureVault now performs:

1. `check_input_settings`
2. a real `RawInputStream` open/close probe

This is intended to reject endpoints such as the reference laptop's WDM-KS device that was enumerated but failed with `PaErrorCode -9996` when a stream was opened.

`default` device selection now means:

1. prefer an actually usable PortAudio/Windows default device;
2. otherwise select the highest-ranked usable microphone endpoint;
3. on Windows, WASAPI is preferred over legacy interfaces when other evidence is comparable;
4. Stereo Mix / speaker-like endpoints are strongly deprioritized.

Device numeric IDs are runtime identifiers and must not be treated as stable across Windows reboots or driver changes. The GUI probes again on launch/refresh.

## Automated validation in build environment

```text
15 passed
1 GUI test skipped because PySide6 is unavailable in the isolated build container
```

The skipped test is guarded with `pytest.importorskip("PySide6")`. On the user's Stage 2 environment, `pip install -e ".[dev]"` installs PySide6 and this GUI construction test should execute.

## User acceptance tests

1. `pip install -e ".[dev]"`
2. `pytest -ra`
3. `lecturevault probe-input-devices`
4. Confirm the known WASAPI microphone is `USABLE` and preferably `RECOMMENDED`.
5. Confirm the previously failing WDM-KS endpoint is `UNUSABLE` if Windows still exposes it in the same way.
6. `lecturevault gui`
7. Confirm GUI opens.
8. Confirm the usable microphone list is populated and unusable devices are absent.
9. Start a new test lecture.
10. Confirm timer and level meter move while speaking.
11. Test IMPORTANT / UNCLEAR / EXAM markers.
12. Test Pause → wait → Resume.
13. Stop & Save.
14. `lecturevault show-lecture --lecture-id <ID>`
15. Confirm final WAV duration excludes the pause interval and marker_count is 3.
16. Play the WAV manually and confirm audio quality is normal.

## Stage 2 PASS gate

Stage 2 may be tagged `stage2-pass` only after all automated tests and the real GUI hardware smoke test pass.
