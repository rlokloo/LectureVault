# Apply Stage 7.5 — Golden Transcript Materialization

Stage 7.5 freezes the authoritative Stage 7.4 resolved view into immutable/versioned Golden Transcript artifacts.

## Apply on Windows / Git Bash

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
unzip -o LectureVault_stage75_golden_transcript_overlay.zip
python -m pip install -e ".[dev]"
```

## Regression

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version: `0.12.6`.

## Materialize Golden Transcript

```bash
lecturevault materialize-golden-transcript \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage75_golden_$(date +%Y%m%d_%H%M%S).json"
```

For the current L01 state (Stage 7.2.2 ambiguity count 0), Golden v1 should contain the same text as RAW, with zero applied resolution links.

Re-run the same command without changing RAW/current resolutions. It must return `reused=true`, the same `golden_pk`, and the same version number without rewriting either artifact.

List versions:

```bash
lecturevault list-golden-transcripts \
  --lecture-id TSDA-2026F-20260910-L01
```

## Contract

- Golden is lecture-level, not one file per correction.
- Every current `AUTO_RESOLVED` and `MANUALLY_ACCEPTED` span is mandatory in Golden text.
- `REVIEW_REQUIRED`, `UNRESOLVED`, `MANUALLY_REJECTED` preserve RAW.
- exact same RAW + current-resolution snapshot => reuse existing Golden version.
- changed current-resolution snapshot => create a new Golden version.
- prior Golden directories/files are never overwritten.
- JSON and TXT artifact hashes are verified before reuse.
