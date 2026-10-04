# GUI logging 0.30.1 audit

Contract: every major Recorder GUI operation must be visible in the terminal and persisted to the configured LectureVault log file through Python logging. Existing database/schema and GUI behavior remain unchanged.

Covered events: logging bootstrap, GUI event-loop/window lifecycle, resource preparation/binding/unbinding, recording start/pause/resume/marker/finalize, external recording import, and Stage 3 audio processing. Worker exceptions use `LOGGER.exception` so tracebacks are persisted.
