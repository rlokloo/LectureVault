# Apply Stage 4 — Multilingual GPT-Transcribe

Apply this patch to the existing canonical repository; do not create a new virtual environment.

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate

git status
unzip -o /c/Users/kimjy/Downloads/LectureVault_stage4_patch_v1.zip -d .
pip install -e ".[dev]"
pytest -ra
```

Expected on the user's Windows environment: **32 passed**.

## API key

Copy `.env.example` to `.env` and edit the local file only:

```bash
cp .env.example .env
```

`.env` is ignored by Git. Never commit or paste the API key into chat/logs.

## First low-cost smoke test

Use an already Stage-3-validated short lecture (for example L08):

```bash
lecturevault transcribe \
  --lecture-id TSDA-2026F-20260909-L08
```

Then inspect:

```bash
lecturevault show-transcript \
  --lecture-id TSDA-2026F-20260909-L08

lecturevault show-lecture \
  --lecture-id TSDA-2026F-20260909-L08
```

Run the same `transcribe` command again. It should return `reused=true` and make no new API calls.

If a transcription fails after some chunks completed:

```bash
lecturevault transcribe \
  --lecture-id <LECTURE_ID> \
  --retry
```

Successfully cached chunks are reused.
