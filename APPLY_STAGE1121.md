# Apply Stage 11.2.1

1. Overlay this patch onto a Stage 11.2 / LectureVault 0.18.2 working tree.
2. Reinstall editable package: `pip install -e ".[dev]"`.
3. Run focused tests: `pytest tests/test_stage112_concept_knowledge_graph.py tests/test_stage1121_relation_endpoint_hardening.py -q`.
4. Run the full regression suite: `pytest -ra`.
5. No database migration is required; schema remains v16.
6. Rebuild the same L01 concept graph with `build-concept-graph`. The changed contract/prompt/cache versions force a new graph run/API call rather than reusing the Stage 11.2 run.
7. Audit the new relations before running `publish-concept-graph`. The previous invalid `Quadratic and Linear Model Comparison --CONTRASTS_WITH--> Linear Trend Model` edge should be absent unless actual operand concept nodes exist.
8. Re-run the same graph build to confirm API-zero reuse before Obsidian publication.
