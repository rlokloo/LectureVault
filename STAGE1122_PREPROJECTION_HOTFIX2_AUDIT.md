# Stage 11.2.2 Pre-projection Hotfix 2 Audit

## Finding

The first Stage 11.2.2 overlay changed the concept-linked Lecture renderer/contract identity to Stage 11.2.2 v2 even though this patch does not change the rendered Lecture Note semantics. `ObsidianPublisher` includes these identity strings in its publication input hash, so the change would force a new immutable Lecture revision on the first Stage 11.2.2 projection even when the existing concept-linked publication is intact.

## Correction

`ConceptGraphPublisher` again passes:
- renderer: `stage112-concept-linked-obsidian-v1`
- contract: `stage112-concept-linked-publication-v1`

This leaves Concept projection hardening and Stable Lecture Anchor behavior independent from Lecture Note renderer identity. Existing immutable Lecture versions are still preserved; an actually changed Lecture Note or user-edited latest publication still follows normal versioning rules.

The repository file is also normalized to exactly one newline at EOF to clear `git diff --check`.

## Verification

Focused suite after the correction: 25 passed.

A new regression test explicitly creates an intact Stage 11.2 concept-linked Lecture publication and verifies that Stage 11.2.2 graph publication reuses it without allocating another Lecture version.
