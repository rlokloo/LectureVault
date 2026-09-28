# Apply Stage 13.3.3 — Cross-Lecture Comparison & Coverage

Baseline: accepted Stage 13.3.2 (`0.26.0`, schema v21).
Target: LectureVault `0.27.0`, schema remains v21.

This overlay adds the Stage 13.3.3 comparison/coverage layer. It does not require a schema migration because the additive v21 tables were created in Stage 13.3.1.

After overlaying the files and activating the existing Python 3.11 virtual environment:

```bash
python -m pip install -e .

python - <<'PY'
import lecturevault
from lecturevault.db.schema import SCHEMA_VERSION
print("lecturevault =", lecturevault.__version__)
print("schema =", SCHEMA_VERSION)
PY
```

Expected:

```text
lecturevault = 0.27.0
schema = 21
```

Focused acceptance:

```bash
pytest -q \
  tests/test_stage132_grounded_qa.py \
  tests/test_stage1331_query_planning.py \
  tests/test_stage1332_multihop_retrieval.py \
  tests/test_stage1333_comparison_coverage.py
```

Then run the complete suite with `pytest -q` and confirm the explicit LectureVault test summary.

Do not commit/tag until live comparison, partial coverage, reuse, HOLD, and outside-corpus acceptance are complete.
