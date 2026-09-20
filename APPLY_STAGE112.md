# Apply Stage 11.2

1. Overlay this patch onto a `stage11-pass` / LectureVault 0.18.1 working tree.
2. Reinstall editable package: `pip install -e ".[dev]"`.
3. Run `pytest tests/test_stage112_concept_knowledge_graph.py -q` and `pytest -ra`.
4. Back up the production SQLite DB before migration.
5. Run `lecturevault init` to migrate schema v15 -> v16.
6. Build the L01 graph with `build-concept-graph` pinned to the completed Stage 10.3 resolution run.
7. Re-run the same build to verify API-zero reuse.
8. Publish with `publish-concept-graph` to a test vault and inspect the Obsidian graph before production use.
