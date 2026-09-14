# Apply Stage 6 — Course Lexicon

Stage 6 builds a grounded technical-term lexicon from the latest Stage 5 resource blocks and, when available, Stage 5.5 visual analyses.

## Apply

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate

unzip -o \
  /c/Users/kimjy/Downloads/LectureVault_stage6_patch_v1.zip \
  -d .

pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
lecturevault init
```

Expected package version: `0.9.0`.

## Build the TSDA lexicon

```bash
lecturevault build-lexicon \
  --course TSDA \
  --term 2026F
```

Inspect ranked terms:

```bash
lecturevault list-lexicon \
  --course TSDA \
  --term 2026F \
  --limit 50
```

Inspect one term's aliases and provenance:

```bash
lecturevault show-lexicon-term \
  --term-pk <TERM_PK>
```

## Relevant keyword routing

Course-wide baseline:

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --keyword-limit 40
```

Lecture-aware ranking (uses lecture sequence/week hints and an existing raw transcript when available):

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01 \
  --keyword-limit 40
```

Query-aware ranking:

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --query "stationarity autocorrelation regression" \
  --keyword-limit 30
```

## Optional STT integration for future lectures

Once the lexicon has been built, future Stage 4 transcription can opt into Stage 6 hints:

```bash
lecturevault transcribe \
  --lecture-id <AUDIO_VALIDATED_LECTURE_ID> \
  --auto-keywords \
  --keyword-limit 40
```

Do **not** re-transcribe an already `TRANSCRIBED` lecture only to test this flag. The lexicon keyword set is part of the Stage 4 fingerprint, so use it on a future/untranscribed lecture.

## Reuse check

Without changing course resources or visual analyses, rerun:

```bash
lecturevault build-lexicon --course TSDA --term 2026F
```

Expected: `reused=true` and the same `build_pk` / `input_hash`.
