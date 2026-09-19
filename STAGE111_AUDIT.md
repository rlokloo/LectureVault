# Stage 11.1 Audit — Target-Scoped Publication Versioning

Stage 11.1 hardens Obsidian publication version allocation after production testing exposed that a publication in one Vault advanced the version number in a different Vault.

Acceptance coverage includes:

- package 0.18.1 / schema v15
- transactional v14 → v15 `published_notes` rebuild
- preservation of existing publication rows and output paths
- removal of legacy `UNIQUE(lecture_pk, version_number)`
- version allocation scoped by lecture + resolved vault path + lecture-notes directory
- two independent Vaults both receiving v001 on first publication
- same-target identical publication reuse with zero write
- same-target user edit preservation with v002 creation
- output-path uniqueness and atomic no-overwrite behavior retained

The migration intentionally does not renumber historical publications. A target that already received `__v002.md` under the old global allocator keeps that history; fresh targets begin at v001 after Stage 11.1.
