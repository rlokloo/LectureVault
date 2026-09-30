# Apply Stage 13.4.1

Target: LectureVault 0.28.0 / schema v22.

This overlay is additive. Preserve all existing DB history, artifacts, user edits, and prior Q&A runs.

After overlaying the files:
1. install editable package in the existing Python 3.11 venv;
2. run `lecturevault init` once to add the v22 session tables;
3. run Stage 13.4.1 focused tests and the full suite;
4. perform live session acceptance before commit/tag.
