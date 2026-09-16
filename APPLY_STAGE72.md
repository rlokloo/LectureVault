# Apply Stage 7.2 — Deterministic Technical-Term Ambiguity Detection

Stage 7.2 adds deterministic technical-term ambiguity detection and verified candidate generation on top of the immutable Stage 7.1 contract.

## Scope

Implemented:

- deterministic fuzzy detection over immutable `RAW` transcript segments;
- candidate universe restricted to:
  - Stage 6 lecture-routed lexicon terms;
  - terms with exact evidence in the lecture's pinned `PRIMARY` resource versions;
  - Stage 6 validated aliases;
- exact/known-valid technical surfaces protected from fuzzy rewriting;
- precision-first overlap handling and acronym one-edit handling;
- `UNCLEAR` markers used only as sensitivity/evidence signals;
- candidate/evidence persistence into the Stage 7.1 tables;
- candidate-universe SHA-256 fingerprint in the detector report/generator version;
- idempotent detector reruns for an unchanged candidate universe;
- CLI command `lecturevault detect-ambiguities`;
- JSON audit export with no-overwrite semantics.

Not implemented in Stage 7.2:

- LLM semantic resolution;
- `AUTO_RESOLVED` decisions;
- manual review UI;
- audio re-listening / re-STT;
- Golden Transcript materialization.

## Apply

From Git Bash at the LectureVault root:

```bash
source .venv/Scripts/activate
unzip -o LectureVault_stage72_deterministic_ambiguity_detector_overlay.zip
python -m pip install -e ".[dev]"
```

Expected package version:

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
```

```text
0.12.1
```

Schema remains Stage 7.1 schema v7:

```bash
python - <<'PY'
from lecturevault.db.schema import SCHEMA_VERSION
print("SCHEMA_VERSION =", SCHEMA_VERSION)
PY
```

Expected:

```text
SCHEMA_VERSION = 7
```

## Test

```bash
pytest -ra
```

## Run on a lecture

```bash
lecturevault detect-ambiguities \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage72_ambiguities_$(date +%Y%m%d_%H%M%S).json"
```

The command persists ambiguity/candidate/evidence rows, but does **not** create a resolution and does **not** modify the RAW transcript.

Important report fields:

- `detector_version=stage72-detector-v1`
- `generator_version=stage72-candidates-v1:<candidate-universe-hash-prefix>`
- `candidate_universe_hash=<sha256>`
- `detected_ambiguity_count=<n>`

## Safety contract

Stage 7.2 must not:

- overwrite RAW transcript text;
- call the transcription backend;
- call the Stage 6 semantic LLM router;
- manufacture a verified candidate from external LLM knowledge;
- create `AUTO_RESOLVED` or any other resolution row.

`eligible_for_auto_resolution=true` on a candidate means only that its provenance source is verified and therefore may be considered by the future Stage 7.3 precision gate. It is **not** an automatic correction decision.
