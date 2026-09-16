# Apply Stage 7.7 — PRIMARY Notebook CODE_IDENTIFIER Support

This overlay upgrades LectureVault 0.12.9 to 0.13.0 without a database migration. Schema remains v8.

Stage 7.7 adds a deliberately narrow CODE_IDENTIFIER candidate family for uppercase identifiers that are exactly attested in currently bound PRIMARY notebook code cells. It does not broaden the generic technical-term fuzzy detector and it never mutates RAW transcript text.

## Apply on Windows / Git Bash

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
unzip -o LectureVault_stage77_code_identifier_overlay.zip
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version: `0.13.0`. `SCHEMA_VERSION` remains `8`.

## Real-data acceptance — L01

Detection is deterministic and does not call an external API:

```bash
lecturevault detect-ambiguities \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage77_detect_$(date +%Y%m%d_%H%M%S).json"
```

For the current L01 PRIMARY notebook and RAW C0004, the important acceptance signal is that the human-verified `ADL` / `AAPL` benchmark gap is surfaced as `family=CODE_IDENTIFIER`, with `AAPL` supplied from exact PRIMARY `NOTEBOOK_CODE` evidence. The real-data count must be inspected rather than assumed from synthetic tests.

Semantic resolution is a separate step and **does call the configured OpenAI model when no exact resolution cache exists**:

```bash
lecturevault resolve-ambiguities \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage77_resolve_$(date +%Y%m%d_%H%M%S).json"
```

AUTO is permitted only if the selected candidate passes both the deterministic CODE_IDENTIFIER gate and the semantic STRONG/high-confidence gate. Otherwise RAW is preserved as REVIEW_REQUIRED/UNRESOLVED.

If accepted resolutions change, materialize a new immutable Canonical Transcript version and rerun the benchmark:

```bash
lecturevault materialize-canonical-transcript \
  --lecture-id TSDA-2026F-20260910-L01

lecturevault benchmark-evaluate \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage77_eval_$(date +%Y%m%d_%H%M%S).json"
```

Do not delete or rewrite prior Canonical, Gold Reference, or evaluation artifacts.
