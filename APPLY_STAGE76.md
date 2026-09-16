# Apply Stage 7.6 — Evaluation Benchmark Foundation

Stage 7.6 adds selected-sample human Gold References and reproducible evaluation metrics. It does **not** require full-lecture manual transcription.

## Apply

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
unzip -o LectureVault_stage76_evaluation_benchmark_overlay.zip
python -m pip install -e ".[dev]"
```

## Regression

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
python - <<'PY'
from lecturevault.db.schema import SCHEMA_VERSION
print("SCHEMA_VERSION =", SCHEMA_VERSION)
PY
```

Expected package/schema: `0.12.8` / `8`.

## Benchmark workflow

Register only selected RAW segments:

```bash
lecturevault benchmark-add-sample \
  --lecture-id TSDA-2026F-20260910-L01 \
  --segment-id C0003 \
  --sample-kind TECHNICAL_DENSE
```

List samples:

```bash
lecturevault benchmark-list-samples \
  --lecture-id TSDA-2026F-20260910-L01
```

Export an editable starting transcript for one sample:

```bash
lecturevault benchmark-export-reference-template \
  --sample-pk <sample_pk> \
  --output "benchmark/L01_C0003_reference.txt"
```

The exported template is **not** Gold Reference. Listen only to that selected audio segment, edit the text until it matches the audio, then freeze it explicitly:

```bash
lecturevault benchmark-set-gold-reference \
  --sample-pk <sample_pk> \
  --reference-file "benchmark/L01_C0003_reference.txt" \
  --technical-term "time series" \
  --technical-term "decomposition" \
  --technical-term "PHQ-9" \
  --annotator "USER" \
  --human-verified
```

Technical terms are optional for WER/CER, but Stage 7 technical-term precision/recall metrics require them.

Evaluate all registered samples that currently have Gold Reference:

```bash
lecturevault benchmark-evaluate \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage76_eval_$(date +%Y%m%d_%H%M%S).json"
```

List immutable evaluation runs:

```bash
lecturevault benchmark-list-runs \
  --lecture-id TSDA-2026F-20260910-L01
```

## Storage

- Gold Reference: `data/evaluation/gold_reference/<lecture>/<sample>/gold_vNNNN/`
- Reports: `data/evaluation/reports/<lecture>/stage76_*.json`
- Normal Canonical Transcript stays under the existing canonical/legacy-compatible Stage 7.5.1 storage.
