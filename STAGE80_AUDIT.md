# Stage 8.0 Audit

Baseline reviewed: Stage 7 / package 0.13.0 / schema v8.

Stage 8.0 decisions frozen:

- claim type: `LECTURE_CLAIM`
- categories: `DEFINITION`, `EXPLANATION`, `EXAMPLE`, `PROCEDURE`, `RESULT`, `ADMINISTRATIVE`, `OTHER`
- statuses: `EXTRACTED`, `UNCERTAIN`, `BLOCKED`
- resource-only content: context/conflict evidence only; never a lecture claim

Implementation notes:

- package version: 0.14.0
- schema version: v9
- migration strategy: additive Stage 8 tables; legacy generic claim tables retained
- Canonical artifact and text hashes are pinned per extraction run
- PRIMARY evidence requires exact bound resource/version/block provenance
- critical unresolved ambiguity dependency is incompatible with `EXTRACTED`
- overlap duplicates are explicit same-run relations

Validation performed in the assistant Linux container:

- Stage 8.0 acceptance tests: 7 passed initially
- full suite after first implementation: 278 passed, 1 skipped
- skipped: `tests/test_recorder_gui.py` because PySide6 is unavailable in this container

Windows/Python 3.11, GUI/COM, production DB migration and real L01 data have not yet been executed in this environment. The user's local Stage 7 baseline remains the authoritative Windows baseline until the patch is applied and tested there.
