# LectureVault 0.30.2 — Selective Lecture Purge

## Purpose

Provide a conservative maintenance path for removing development/test lectures while preserving explicitly named real lectures and shared course-level data.

## Contract

- SQLite schema remains v22.
- `purge-lectures` is read-only unless `--confirm` is supplied.
- At least one `--keep-lecture-id` is mandatory.
- Purge targets are all other lectures in the requested course/term.
- A Search Corpus containing any purge target is removed as an immutable unit; dependent grounded-Q&A runs and conversational sessions are removed with it.
- FK `SET NULL` dependencies are preserved; `CASCADE`/`RESTRICT`/`NO ACTION` dependencies are included in the purge closure.
- Shared course resources, resource versions, and course lexicon rows are not selected merely because a lecture binding is removed.
- Before execution, the SQLite database is backed up to `data/backups/lecture_purge_<UTC>.sqlite3`.
- Managed files under `data/` are moved to `data/purge_archive/<UTC>/`; they are not permanently erased.
- External paths, including external Obsidian publication paths, are reported and preserved.
- `PRAGMA foreign_key_check` must be clean before commit.

## Intended TSDA cleanup

```bash
lecturevault purge-lectures \
  --course TSDA \
  --term 2026F \
  --keep-lecture-id TSDA-2026F-20260910-L01
```

Review the complete dry-run output. Execute only after confirming that the keep/purge sets are correct:

```bash
lecturevault purge-lectures \
  --course TSDA \
  --term 2026F \
  --keep-lecture-id TSDA-2026F-20260910-L01 \
  --confirm
```
