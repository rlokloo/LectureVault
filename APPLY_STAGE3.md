# Apply Stage 3 Patch

Canonical repository:

`C:\Users\kimjy\Desktop\LectureVault`

Git Bash workflow:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate

git status
```

The working tree should be clean before applying the patch.

Extract the patch into the current repository root. If the ZIP is in Downloads:

```bash
unzip -o \
  /c/Users/kimjy/Downloads/LectureVault_stage3_patch_v1.zip \
  -d .
```

Update the existing environment; do not create a new `.venv`:

```bash
pip install -e ".[dev]"
```

Verify package/dependencies:

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
python -c "import numpy; print(numpy.__version__)"
```

Expected LectureVault version: `0.4.0`.

Regression tests:

```bash
pytest -ra
```

Expected on the user's PySide6-enabled environment: `21 passed`.

Process the existing L08 real WAV:

```bash
lecturevault process-audio \
  --lecture-id TSDA-2026F-20260909-L08
```

Then inspect:

```bash
lecturevault show-lecture \
  --lecture-id TSDA-2026F-20260909-L08

find data/audio/processing/TSDA-2026F-20260909-L08 -type f
```

Run the same process command a second time. It should reuse the successful manifest rather than regenerating the stage:

```bash
lecturevault process-audio \
  --lecture-id TSDA-2026F-20260909-L08
```

Expected: `reused=true`.

For a new GUI recording, `lecturevault gui` now has an enabled Stage 3 auto-processing checkbox. After `Stop & Save`, audio processing runs in a background Qt thread and should end in `AUDIO_VALIDATED`.

Do not tag Stage 3 until the real-audio checks pass.
