# Apply Stage 13.3.1 — Query Plan Foundation

Baseline: `stage132-pass` / LectureVault 0.24.0 / schema v20.

This patch is additive and upgrades LectureVault to 0.25.0 / schema v21. It adds query-plan persistence, deterministic planning for simple requests, a closed-vocabulary structured planner for complex requests, exact-request early reuse, and read-only plan reconstruction through `show-qa-run`.

After overlaying the patch in the project root:

```bash
source .venv/Scripts/activate
python -m pip install -e .
lecturevault init
pytest -q tests/test_stage131_cli_read_only.py \
  tests/test_stage131_cli_utf8.py \
  tests/test_stage131_retrieval.py \
  tests/test_stage131_search_corpus.py \
  tests/test_stage132_grounded_qa.py \
  tests/test_stage1331_query_planning.py
pytest -q
```

Expected Windows/Python 3.11 target after this patch: `429 passed, 0 skipped, 0 failed, 0 errors`.

Do not delete or rewrite historical Q&A/search/verification/graph rows. Do not commit/tag until live acceptance is complete.
