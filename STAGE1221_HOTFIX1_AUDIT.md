# Stage 12.2.1 Hotfix 1 Audit

Observed production issue:
- Review Console opened successfully and displayed pipeline history correctly.
- L01 had no pending ambiguity items, so `AudioEvidencePlayer.load()` was never called.
- The footer therefore stayed at `00:00:00 / 00:00:00` even though the lecture has a finalized master recording.
- The lecture selector also displayed the coarse lecture lifecycle `TRANSCRIBED` without identifying it as a source lifecycle value, while the selected pipeline was already `COMPLETED_WITH_HELD_SECTIONS`.

Fix:
- added read-only `ReviewConsoleService.lecture_audio_source()`;
- preload master audio whenever the selected lecture is refreshed;
- feed DB `duration_sec` to the player so total duration is visible immediately while Qt multimedia loads metadata asynchronously;
- added `AudioEvidencePlayer.clear()` and disabled Play when no source is loaded;
- preserve evidence range behavior for explicit segment playback;
- label selector lifecycle as `source=<status>` to distinguish it from pipeline status;
- added regression coverage for master-audio lookup and Qt preload behavior.

Contract impact:
- no schema change;
- no write on console open;
- no audio mutation/copying;
- master WAV remains the playback source;
- segment ranges remain chunk/segment-level provenance, not sentence timestamps.

Assistant validation:
- focused Review Console / pipeline tests passed except Qt-dependent tests skipped where PySide6 is unavailable;
- complete non-Qt test file groups passed with no failures.
- Windows/PySide6 remains the final authority for the Qt preload test.
