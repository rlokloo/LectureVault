# Stage 11.2.2 Audit — Obsidian Graph Projection Hardening

Implemented in this patch:

- Graph-run isolation for Concept Note relations, mentions, summaries, evidence, and backlinks.
- Explicit target-scoped active projection selection keyed by vault + lecture notes dir + concepts dir + lecture.
- Safe v16 bootstrap from intact graph-linked Lecture Note publications; ambiguous/unexplained legacy Concept state is refused rather than erased.
- Multi-lecture union semantics: replacing one lecture's active graph does not remove another lecture's active graph contribution.
- Directional relation labels, including `USED_FOR` / `Uses` on reverse traversal.
- Stable Lecture Anchor at `<lecture_notes_dir>/Lectures/<lecture_id>.md`.
- Anchor -> latest verified publication and Anchor -> active Concept links.
- Concept -> Anchor backlinks.
- Managed-block protection for Concept Notes and Lecture Anchors, including duplicate/malformed marker rejection and a write-time race check.
- Idempotent Concept/Anchor publication registry updates when stored state is unchanged.
- Additive SQLite schema v17; no historical graph/publication rows are deleted or renumbered.
- Package version 0.18.4.

New schema tables:

- `concept_graph_projection_selections`
- `lecture_anchor_publications`

Regression coverage added:

- old graph relation remains in DB but cannot leak into a newer selected projection;
- `USED_FOR` renders `Used for` / `Uses` without reversing the DB edge;
- stable Anchor creation, idempotence, user-owned content preservation, and managed-block conflict refusal;
- replacing L01 selection preserves a separate L02 active relation;
- simulated v16 -> v17 additive migration preserves prior relation history.

Assistant-container verification:

- focused Stage 11 / 11.2 / 11.2.1 tests passed after updates;
- Stage 11.2.2 tests: 5 passed;
- full suite was executed in three file batches because one monolithic run exceeded the container time limit:
  - batch 1: 68 tests passed
  - batch 2: 231 tests passed
  - batch 3: 68 tests passed
  - total: 367 tests passed

The container used Python 3.13, not the user's supported Windows Python 3.11 environment.
Production acceptance therefore remains required on the user's repository and `LectureVaultTest2` vault.
The uploaded source snapshot did not include the production SQLite DB or Git metadata, so the real v16->v17 migration,
L01 six-edge projection, graph-build reuse, and Git working tree state have not yet been claimed as production-verified.
