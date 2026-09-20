# Apply Stage 11.2.2 — Obsidian Graph Projection Hardening

Baseline: latest LectureVault 0.18.3 source with Stage 11.2 and Stage 11.2.1 already applied.

This patch advances the package to 0.18.4 and the SQLite schema to v17.
The migration is additive: existing graph runs, relations, evidence, lecture-note publications,
and Concept Note publication rows are not deleted or renumbered.

## Apply

From Git Bash in `/c/Users/kimjy/Desktop/LectureVault`:

```bash
# 1) Back up the DB before migration.
cp data/lecturevault.sqlite3 "data/lecturevault.sqlite3.stage1122-prepatch.bak"

# 2) Overlay the patch files into the repository root, then reinstall.
source .venv/Scripts/activate
pip install -e ".[dev]"

# 3) Verify package/schema and run focused tests.
python - <<'PY'
import lecturevault
from lecturevault.db.schema import SCHEMA_VERSION
print("lecturevault", lecturevault.__version__)
print("schema", SCHEMA_VERSION)
PY

pytest -q \
  tests/test_stage11_obsidian_publication.py \
  tests/test_stage112_concept_knowledge_graph.py \
  tests/test_stage1121_relation_endpoint_hardening.py \
  tests/test_stage1122_graph_projection_hardening.py

# 4) Run the full Windows regression suite.
pytest -q
```

Expected code contract after reinstall:
- LectureVault 0.18.4
- SQLite schema v17

Do not rebuild the L01 concept graph. Reuse the already accepted Stage 11.2.1 graph:
`graph_55a962f78f4846e8821f1fc7383d8fa2`.

## Production projection test — LectureVaultTest2

```bash
lecturevault publish-concept-graph \
  --lecture-id TSDA-2026F-20260910-L01 \
  --graph-run-pk graph_55a962f78f4846e8821f1fc7383d8fa2 \
  --vault-path "/c/Users/kimjy/Desktop/LectureVaultTest2" \
  --lecture-notes-dir "LectureVault" \
  --concepts-dir "LectureVault/Concepts"
```

The first Stage 11.2.2 publication should migrate the target into an explicit active
projection selection, repair stale managed Concept blocks, and create the stable anchor:

`LectureVault/Lectures/TSDA-2026F-20260910-L01.md`

It must not delete or rename v001/v002/v003, old graph runs, relations, or evidence.
It must not call the relation extraction API.

Run the same command again. The second run should create no new Lecture Note version,
perform no Concept/Anchor content write, and make no provider call.

## Manual audit points

1. The obsolete relation is absent from both relevant Concept Notes:
   `Quadratic and Linear Model Comparison --CONTRASTS_WITH--> Linear Trend Model`.
2. The six accepted Stage 11.2.1 relations remain represented.
3. `USED_FOR` renders as `Used for` on the source Concept and `Uses` on the target Concept.
4. `Time Series Forecasting` remains outside the verified Concept graph.
5. All 18 Concept Notes backlink to the stable Lecture Anchor, not directly to v003.
6. The Anchor links to the latest intact verified Lecture Note publication and to the active academic Concepts.
7. Existing user-owned content outside managed blocks remains byte-preserved.
8. Editing text inside a managed block causes publication to refuse overwrite.
