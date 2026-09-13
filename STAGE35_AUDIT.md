# Stage 3.5 Audit — External Audio Ingestion

## Scope

Stage 3.5 adds a second lecture-audio entry path without changing the Stage 3
processing contract.

Supported external input extensions:

- `.wav`
- `.m4a`
- `.mp3`
- `.aac`
- `.flac`
- `.mp4` (first audio stream)

## Data contract

User-owned original file:

- never modified;
- never deleted;
- SHA-256 calculated before import.

LectureVault preserved source:

`data/audio/source/<lecture_id>/original.<ext>`

Canonical processing master:

`data/audio/master/<lecture_id>.wav`

Canonical master format:

- WAV
- linear PCM16
- mono
- 48,000 Hz

## Database changes

Schema version: `2`

New table: `recording_sources`

Tracks:

- source type;
- original source path;
- preserved source path;
- original file name/format/size;
- source SHA-256;
- import timestamp;
- recording/lecture relationship.

`source_sha256` is unique to prevent accidental exact duplicate ingestion.

## Source types

Current explicit persisted source type:

`EXTERNAL_IMPORT`

Legacy/direct Recorder lectures with no `recording_sources` row are displayed
as `RECORDER` by `show-lecture`.

## Failure/atomicity policy

Before a Lecture row is created, LectureVault:

1. validates source path/extension;
2. computes source SHA-256;
3. checks duplicate hash;
4. decodes to temporary canonical WAV;
5. validates the temporary canonical WAV.

Thus malformed input does not consume a Lecture sequence.

Before the import commit point, failures roll back the newly-created Lecture and
LectureVault-owned copies. The user's original source is untouched.

Once source/master/DB metadata and the import manifest are committed, Stage 3
is treated as a separate retryable pipeline stage. A Stage 3 failure does not
roll back a valid imported recording.

## Artifacts

- `SOURCE_AUDIO`
- existing `MASTER_AUDIO`
- `AUDIO_IMPORT_MANIFEST`
- existing Stage 3 `AUDIO_PROCESSING_MANIFEST`

## CLI

- `lecturevault import-audio`
- `lecturevault import-audio-batch`

## GUI

Adds `Import Existing Recording…` to the existing Recorder window.
Import/decode/optional Stage 3 processing occurs in a QThread.

## Automated verification

Container validation at patch build time:

- 24 passed
- 1 skipped because PySide6 is unavailable in the build container
- Python compileall: PASS
- real FFmpeg AAC/M4A decode/import regression: PASS

Expected user Windows environment (PySide6 installed): 25 passed.

## Stage 3.5 acceptance criteria

1. Existing `.m4a` can be imported.
2. User-owned original remains byte-identical after import.
3. Preserved source copy hash equals original source hash.
4. Canonical master is PCM16/mono/48 kHz WAV.
5. Exact duplicate source hash is rejected before a new Lecture is consumed.
6. Source metadata is queryable from SQLite.
7. Imported lecture reaches `RECORDED` without Stage 3 processing.
8. Imported lecture reaches `AUDIO_VALIDATED` when automatic Stage 3 succeeds.
9. Existing Stage 0–3 tests remain green.
10. GUI import path works with a real Windows recording.
