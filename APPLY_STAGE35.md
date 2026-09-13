# Apply LectureVault Stage 3.5 Patch

This is an incremental patch for the existing canonical repository:

`C:\Users\kimjy\Desktop\LectureVault`

## 1. Confirm the Stage 3 baseline is clean

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
git status
```

Apply this patch only after Stage 3 has been committed/pushed.

## 2. Extract the patch into the repository root

```bash
unzip -o \
  /c/Users/kimjy/Downloads/LectureVault_stage35_patch_v1.zip \
  -d .
```

## 3. Refresh the existing environment

Do not create a new virtual environment.

```bash
pip install -e ".[dev]"
```

Stage 3.5 adds `imageio-ffmpeg`, which provides a local FFmpeg executable used
for M4A/MP3/AAC/FLAC/MP4 decoding. A separate system FFmpeg install is not
required for the normal LectureVault path.

## 4. Verify package and tests

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected LectureVault version: `0.5.0`.

On the Windows development environment with PySide6 already installed, the
expected test target is `25 passed`.

## 5. Initialize/migrate the existing DB

Any normal LectureVault command calls the non-destructive schema initializer.
You may run explicitly:

```bash
lecturevault init
```

This adds the Stage 3.5 `recording_sources` table and updates schema metadata to
version 2. Existing lectures/recordings are not deleted or rewritten.

## 6. Import one existing Windows Recorder file

Example:

```bash
lecturevault import-audio \
  --file "/c/Users/kimjy/Documents/Recordings/TSDA_20260903.m4a" \
  --course TSDA \
  --term 2026F \
  --sequence 1 \
  --date 2026-09-03
```

Default behavior:

1. hash the user-owned original;
2. reject exact duplicate imports;
3. decode/validate before consuming a Lecture sequence;
4. preserve an immutable source copy under `data/audio/source/<lecture_id>/`;
5. create canonical PCM16 / mono / 48 kHz WAV under `data/audio/master/`;
6. register source metadata/artifacts in SQLite;
7. move the pipeline to `RECORDED`;
8. automatically run the existing Stage 3 audio processor;
9. finish at `AUDIO_VALIDATED` when Stage 3 passes.

To import without running Stage 3 immediately:

```bash
lecturevault import-audio \
  --file "/path/to/file.m4a" \
  --course TSDA \
  --term 2026F \
  --sequence 1 \
  --date 2026-09-03 \
  --no-process-audio
```

## 7. Inspect the imported lecture

```bash
lecturevault show-lecture \
  --lecture-id TSDA-2026F-20260903-L01
```

Stage 3.5 adds output such as:

```text
recording_source=EXTERNAL_IMPORT
recording_source_format=m4a
recording_source_sha256=...
recording_source_preserved_path=...
```

The user's original file is never modified or deleted.

## 8. Batch import

Copy/edit `examples/audio_import_manifest.example.csv`.
Required columns:

```text
file,course,term,date,sequence
```

Then:

```bash
lecturevault import-audio-batch \
  --manifest examples/audio_import_manifest.example.csv \
  --continue-on-error
```

Relative file paths in the CSV are resolved relative to the CSV file itself.

## 9. GUI import

```bash
lecturevault gui
```

The Stage 3.5 GUI adds **Import Existing Recording…**. It uses the currently
selected Course, Date, Lecture sequence, and Stage 3 auto-processing checkbox.
Long decode/process work runs in a Qt worker thread so the GUI remains responsive.

## 10. Commit only after smoke testing

After importing at least one real past recording and checking that the source
copy, canonical WAV, playback, and Stage 3 result are correct:

```bash
git add .
git status
git commit -m "Implement Stage 3.5 external audio ingestion"
git push origin main
git tag stage35-pass
git push origin stage35-pass
```
