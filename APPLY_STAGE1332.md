# Apply Stage 13.3.2 — Multi-hop Retrieval Executor

Baseline: `stage1331-pass` / LectureVault 0.25.0 / schema v21.

This patch upgrades LectureVault to 0.26.0 and keeps schema v21. It activates the retrieval-step tables created in Stage 13.3.1 and adds deterministic multi-hop execution with a hard two-hop bound, exact graph-run isolation, relation-provenance validation, endpoint evidence fetch, retrieval-step history, and zero-call audit cloning on exact-repeat reuse.

After overlaying the patch in the project root:

```bash
source .venv/Scripts/activate
python -m pip install -e .

python - <<'PY'
import lecturevault
from lecturevault.db.schema import SCHEMA_VERSION
print("lecturevault =", lecturevault.__version__)
print("schema =", SCHEMA_VERSION)
PY

pytest -q tests/test_stage131_cli_read_only.py \
  tests/test_stage131_cli_utf8.py \
  tests/test_stage131_search_corpus.py \
  tests/test_stage131_retrieval.py \
  tests/test_stage132_grounded_qa.py \
  tests/test_stage1331_query_planning.py \
  tests/test_stage1332_multihop_retrieval.py
pytest -q
```

Expected Windows/Python 3.11 target after this patch: `433 passed, 0 skipped, 0 failed, 0 errors`.

No database migration is required beyond the already accepted schema v21. Do not delete or rewrite historical search, graph, verification, Q&A, plan, or retrieval rows. Do not commit/tag until live acceptance is complete.
