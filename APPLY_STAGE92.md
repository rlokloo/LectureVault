# Apply Stage 9.2 — Grounded Multilingual Bilingual Note Synthesis

## Baseline

Apply over the completed Stage 9.1 baseline:

- package `0.15.0`
- SQLite schema `v11`
- Windows regression `310 passed`

Stage 9.2 does **not** change the SQLite schema.

## What this patch adds

- package `0.15.1`;
- `lecturevault.notes.synthesis`;
- `NoteSynthesisConfig` and `note_synthesis` app configuration;
- concept-scoped OpenAI structured-output synthesis;
- English/Korean summary pairing over identical supporting claim sets;
- direct preservation policy for Korean/mixed source meaning;
- deterministic claim-coverage validation;
- academic-only Korean AI enrichment in v1;
- per-concept content-addressed cache;
- one repair call for invalid structured output;
- no partial note-row persistence when provider work fails;
- `lecturevault generate-note` CLI;
- final deterministic Stage 9.1 materialization to `structured_note.json` and `note_preview.md`.

## Apply and test

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest tests/test_stage91_note_foundation.py tests/test_stage92_note_synthesis.py -q
pytest -ra
```

No `lecturevault init` is required because schema remains v11.

## Production command

After tests pass, pin both completed Stage 8 runs explicitly:

```bash
lecturevault generate-note \
  --lecture-id TSDA-2026F-20260910-L01 \
  --claim-run-pk claimrun_bf529ab97e454f3e8545c723ccbc6d0a \
  --grouping-run-pk conceptgrouping_4eb33f66504b4d5a95f48293198d27cb
```

This performs real provider calls on the first run. Repeat the identical command only after auditing the first result; an exact completed rerun must report `reused=true` and `provider_call_count=0`.
