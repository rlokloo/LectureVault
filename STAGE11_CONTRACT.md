# Stage 11 Contract — Obsidian Publication & Note Versioning

## Purpose
Publish only completed Stage 10.3 resolved/verified note revisions to version-safe Obsidian Markdown without overwriting user edits or silently publishing held content.

## Versions
- LectureVault: 0.18.1
- SQLite schema: v15
- Publication contract: `stage111-target-scoped-publication-v2`
- Renderer: `stage112-obsidian-writer-v1`
- Artifact schema: `stage11-obsidian-note-v1`

## Source contract
Stage 11 requires a COMPLETED Stage 10.3 resolution run with:
- resolved note revision
- targeted verification run
- final status other than `HOLD`
- verified artifact hashes intact

Stage 9 drafts are never published directly.

## Rendering contract
- READY sections appear in the main note body.
- HOLD sections do not appear in the verified body.
- HOLD section title and blocking reason appear under `Held for Review`.
- AI enrichments resolved with `OMIT_AI_ENRICHMENT` are omitted.
- English → Korean → Additional Explanation — AI ordering is preserved.
- Audio provenance uses chunk-level segment ranges and never merges distinct segments.
- Technical PKs are kept in YAML frontmatter or durable DB/artifact provenance rather than normal prose.

## Versioning contract
- Version namespace is scoped by `(lecture, normalized vault_path, lecture_notes_dir)`.
- First publication in each target: `<lecture_id>.md`
- Subsequent versions in that same target: `<lecture_id>__vNNN.md`
- Same semantic source + intact published file: reuse, no write.
- Existing file content differing from the stored publication SHA is treated as user-edited and is never overwritten.
- Any required new publication writes a new version.
- File creation is atomic/no-overwrite.

## Database
Schema v14 added:
- `note_publication_runs`
- `published_notes`

Existing Stage 8/9/10 rows and artifacts remain immutable.


## Stage 11.1 hardening
Schema v15 removes the legacy `UNIQUE(lecture_pk, version_number)` constraint from `published_notes`. Version allocation now joins `note_publication_runs` and scopes the next version to the exact publication target (`vault_path` + `lecture_notes_dir`). Existing publication rows and output paths are preserved during migration.
