# Stage 7.5 Audit — Immutable / Versioned Golden Transcript

## Scope

Stage 7.5 materializes the Stage 7.4 resolved transcript view into immutable lecture-level Golden Transcript artifacts.

## Implementation

- `src/lecturevault/transcript/golden.py`
  - `GoldenTranscriptMaterializer`
  - accepted-resolution completeness invariant
  - exact output-span lineage
  - immutable `golden_vNNNN` directory allocation
  - content/hash verification before reuse
- `src/lecturevault/db/repository.py`
  - persists Golden link output character spans while preserving the Stage 7.1 API
- `src/lecturevault/app.py`
  - `materialize-golden-transcript`
  - `list-golden-transcripts`
- package version `0.12.6`
- schema remains `7`

## Artifact shape

Each version writes:

- `data/transcripts/golden/<lecture_id>/golden_vNNNN/golden_transcript.json`
- `data/transcripts/golden/<lecture_id>/golden_vNNNN/golden_transcript.txt`

The JSON freezes RAW/current-resolution hashes, applied-resolution hash, segment-level RAW/Golden text, pending/raw-preserving metadata, exact applied resolution PKs, and Golden output character spans.

## Safety invariants

1. RAW transcript is never changed.
2. Every current `AUTO_RESOLVED` and `MANUALLY_ACCEPTED` correction must be reflected in Golden text and linked by `resolution_pk`.
3. RAW-preserving statuses never replace text.
4. Stale detector families cannot enter current Golden lineage.
5. Existing Golden versions are never overwritten.
6. Same frozen snapshot is idempotently reused.
7. Artifact tampering/missing files fail hard rather than being silently regenerated.

## Assistant-side verification

Stage 7.5 tests: `10 passed`.

Full Linux source-tree regression after implementation: `223 passed, 1 skipped`.
The single skip is the existing PySide6 GUI import skip in the assistant Linux runtime.

Windows remains authoritative for the user's runtime.
