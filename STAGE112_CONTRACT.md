# Stage 11.2 Contract — Concept Knowledge Graph

## Purpose
Stage 11.2 adds a stable, provenance-grounded concept layer above per-lecture concept groups. Lecture Notes remain chronological artifacts; Concept Notes are stable cross-lecture nodes. Obsidian Graph View is a projection of LectureVault's internal graph, not the graph source of truth.

## Eligibility
- Only `ACADEMIC` concept sections from a completed Stage 10.3 resolved note are eligible.
- Sections in `effective_held_section_pks` are excluded.
- Relations may use only atomic claims whose final `CLAIM_GROUNDING` verdict is `SUPPORTED`.
- PRIMARY resources cannot create lecture-knowledge edges.

## Stable concept identity
Automatic reuse is intentionally conservative: exact normalized English canonical name + compatible `ACADEMIC` kind. Ambiguous semantic merge is deferred to a later review workflow.

## Relation vocabulary
`PART_OF`, `EXAMPLE_OF`, `USED_FOR`, `EVALUATES`, `CONTRASTS_WITH` only. Generic `RELATED_TO` is forbidden. Every relation requires one or more supported claim/evidence links from its source or target concept.

## Obsidian projection
- Layer 1: versioned Lecture Notes.
- Layer 2: stable Concept Notes under `LectureVault/Concepts` by default.
- Concept-linked Lecture Notes use `[[Concept|English · Korean]]` headings.
- Concept Notes contain Lecture-grounded Knowledge, Related Concepts, Appears In, Evidence, and a user-owned Personal Notes section.

## Edit protection
Concept Notes use a managed block bounded by `LECTUREVAULT:BEGIN/END MANAGED`. Personal edits outside the managed block are preserved. If the managed block itself changes outside LectureVault, publication refuses to overwrite the file and records a conflict state.

## Future Q&A
`knowledge_relations` and `knowledge_relation_evidence` are the machine-readable graph/provenance layer intended for later graph-assisted retrieval and Q&A.
