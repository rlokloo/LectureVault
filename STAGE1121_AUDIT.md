# Stage 11.2.1 Audit — Relation Endpoint Semantic Hardening

Implemented:
- LectureVault version 0.18.3; SQLite schema remains v16.
- Concept graph contract/extractor/prompt/cache/artifact versions bumped to Stage 11.2.1 v2 identities.
- Prompt explicitly requires relation endpoints to be the actual semantic subject/object of the supported proposition.
- Comparison/meta-topic labels such as `X and Y Comparison`, `X vs Y`, or other comparison/contrast topic nodes cannot serve as operands of `CONTRASTS_WITH`.
- If the proper comparison operand is absent from the stable concept registry, the edge is omitted rather than inventing a concept.
- Precision-first deterministic endpoint guard runs both when validating OpenAI/cache output and again at the graph persistence boundary, including custom/test backends.
- Legitimate example/topic nodes are not blanket-filtered; e.g. `Apple Stock Decomposition --EXAMPLE_OF--> Time Series Decomposition` remains valid.
- No schema migration or existing graph/history mutation.

Focused local acceptance:
- `tests/test_stage112_concept_knowledge_graph.py`
- `tests/test_stage1121_relation_endpoint_hardening.py`
- 11 passed.
- `python -m compileall -q src tests` passed.

Production acceptance still required on the user's Windows repository:
- expected Windows total after adding 5 Stage 11.2.1 tests: 366 passed (prior baseline 361), subject to actual local suite count;
- rebuild L01 graph under the new Stage 11.2.1 contract;
- verify the comparison meta-topic edge is absent and the remaining grounded relations stay intact;
- verify identical rebuild returns API-zero reuse;
- only then publish the concept graph to Obsidian.
