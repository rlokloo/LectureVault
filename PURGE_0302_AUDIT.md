# LectureVault 0.30.2 selective purge audit

## Change summary

- Added `lecturevault.maintenance.purge.LecturePurgeService`.
- Added `purge-lectures` CLI with dry-run default and explicit `--confirm` execution.
- Added FK-graph dependency closure instead of ad-hoc table deletion.
- Added immutable Search Corpus contamination invalidation.
- Added pre-purge SQLite backup and reversible managed-file quarantine.
- External publication/source paths are never deleted automatically.
- Bumped package version 0.30.1 -> 0.30.2; schema stays v22.

## Regression coverage

`tests/test_lecture_purge.py` verifies:

1. Dry-run selects only non-kept lectures and does not mutate DB/files.
2. Execution preserves the kept lecture, creates a DB backup, quarantines target-specific managed files, and leaves a clean FK check.
3. A deeply processed lecture with graph/Search Corpus provenance invalidates the contaminated corpus and dependent conversational session while preserving the explicitly kept lecture.
