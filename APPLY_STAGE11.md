# Apply Stage 11

1. Copy this overlay into the LectureVault repository root.
2. Activate the Python 3.11 virtual environment.
3. Run `pip install -e ".[dev]"`.
4. Run the Stage 11 focused tests and then the full test suite.
5. Back up the production SQLite database before migrating schema v13 → v14.
6. Run `lecturevault init` to perform the additive schema migration.
7. Configure `obsidian.vault_path` in `config/app.yaml`, or pass `--vault-path` to `publish-note`.
8. Publish only from a COMPLETED Stage 10.3 resolution run.

CLI:

```bash
lecturevault publish-note \
  --lecture-id <LECTURE_ID> \
  --resolution-run-pk <RESOLUTION_RUN_PK> \
  --vault-path <OBSIDIAN_VAULT_PATH>
```

The first publication writes `<lecture_id>.md`. If that file is later edited, LectureVault never overwrites it; a later publication creates `__v002.md` (then `__v003.md`, etc.).
