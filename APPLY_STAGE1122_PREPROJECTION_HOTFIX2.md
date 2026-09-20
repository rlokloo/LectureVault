# Stage 11.2.2 Pre-projection Hotfix 2

Apply this overlay only after the Stage 11.2.2 graph projection hardening overlay and Windows CRLF hotfix.

Purpose:
- Preserve the existing Stage 11.2 / 11.2.1 concept-linked Lecture publication identity so an intact v003 can be reused rather than creating an unnecessary v004 solely because the Stage 11.2.2 Concept/Anchor publisher changed.
- Remove the extra blank line at EOF in `src/lecturevault/db/repository.py` reported by `git diff --check`.
- Add a regression test proving reuse of an intact `stage112-concept-linked-obsidian-v1` / `stage112-concept-linked-publication-v1` Lecture publication.

No package-version or schema-version change is introduced. The expected versions remain LectureVault 0.18.4 / schema v17.
