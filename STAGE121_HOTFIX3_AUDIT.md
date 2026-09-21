# Stage 12.1 Hotfix 3 Audit

Observed production acceptance issue:

- the resumed L01 pipeline completed with zero provider calls, but `LECTURE_PUBLICATION` reported `COMPLETED/reused=false` and created a new published-note identity immediately before the existing graph-linked projection was reused;
- `CONCEPT_GRAPH_PUBLICATION` consequently reported an update rather than a no-op.

Cause:

- Stage 12.1 called the plain Stage 11 `ObsidianPublisher` before graph publication even when Stage 11.2.2 already had an active graph projection for the same lecture, target and resolution lineage.

Fix:

- when a matching active graph selection exists, Stage 12.1 now publishes using the graph-linked renderer/contract and current concept-link map, so an intact graph-linked publication is reused;
- otherwise the original plain-publication fallback remains for lectures without an active graph projection;
- no old publication or failed/prepared pipeline history is deleted.

Pytest output hardening:

- project-level implicit `-q` is removed from `pyproject.toml`;
- `tests/conftest.py` emits an explicit `LectureVault test summary: N passed, N skipped, N failed, N errors` line even when the environment or caller supplies multiple quiet flags.
