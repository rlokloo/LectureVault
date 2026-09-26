# Apply Stage 13.2 — Grounded Q&A

Stage 13.2 is an additive overlay on the Stage 13.1 baseline.

## Baseline

- LectureVault 0.23.0
- SQLite schema v19
- completed Stage 13.1 search corpus
- Windows / Python 3.11 / existing single `.venv`

After overlaying the patch, install the updated editable package and initialize the additive schema through the normal write-capable initialization path:

```bash
source .venv/Scripts/activate
python -m pip install -e .
lecturevault init
```

Expected version state:

```bash
python - <<'PY'
import lecturevault
from lecturevault.db.schema import SCHEMA_VERSION
print("lecturevault =", lecturevault.__version__)
print("schema =", SCHEMA_VERSION)
PY
```

Expected:

```text
lecturevault = 0.24.0
schema = 20
```

## Focused verification

```bash
pytest -q \
  tests/test_stage131_cli_read_only.py \
  tests/test_stage131_cli_utf8.py \
  tests/test_stage131_search_corpus.py \
  tests/test_stage131_retrieval.py \
  tests/test_stage132_grounded_qa.py
```

Expected Stage 13.1/13.2 focused summary:

```text
LectureVault test summary: 20 passed, 0 skipped, 0 failed, 0 errors
```

Then run the full suite:

```bash
pytest -q
```

For the uploaded Windows baseline that previously reported 412 passes, Stage 13.2 adds 12 tests, so the expected full Windows/Python 3.11 summary is:

```text
LectureVault test summary: 424 passed, 0 skipped, 0 failed, 0 errors
```

Do not commit/tag until the local Windows full suite and the live acceptance checks below pass.

## Offline acceptance

Confirm the existing search path remains provider-free and read-only:

```bash
OPENAI_API_KEY= lecturevault search \
  --course TSDA \
  --term 2026F \
  --query "잔차가 뭐야?" \
  --limit 3
```

## Grounded Q&A acceptance

A live `ask` requires the configured provider key. Start with a question that is clearly represented in the Stage 13.1 corpus:

```bash
lecturevault ask \
  --search-corpus-run-pk searchcorpus_5c44837733f44aa79767bf3eb7ac0420 \
  --question "잔차가 뭐야?"
```

Expected properties:

- `outcome=ANSWERED` only when every factual unit has exact evidence citations and passes the separate grounding verifier;
- citation output includes the selected graph, section, claim, and exact evidence PK; relation answers additionally expose relation/relation-evidence PKs;
- no AI-enrichment text is used as lecture evidence;
- conflicting lecture descriptions are attributed rather than silently merged;
- final resolution HOLD and accepted warnings remain distinct.

Run the same command again. With an identical context, the second request should create a new `qa_run_pk`, set `reused=true`, point to the prior run through `reused_from_qa_run_pk`, and report `provider_call_count=0`.

Inspect persisted history without mutating it:

```bash
lecturevault list-qa-runs --course TSDA --term 2026F
lecturevault show-qa-run --qa-run-pk <QA_RUN_PK>
```

Use a clearly absent topic to verify abstention:

```bash
lecturevault ask \
  --search-corpus-run-pk searchcorpus_5c44837733f44aa79767bf3eb7ac0420 \
  --question "qzjxv completely absent topic"
```

Expected: `outcome=ABSTAINED`, no factual answer units, and no general-knowledge fill-in.
