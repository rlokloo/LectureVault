# Apply Stage 12.2.2

Stage 12.2.2 implements the Verification Review tab in the Review Console.

- Package: LectureVault 0.21.0
- SQLite schema: v18 (unchanged; no migration)
- Completed and READY_FOR_REVERIFY resolution runs are read-only in the UI.
- Resolution decisions append/update the existing Stage 10.3 resolution overlay; source claims/notes remain immutable.

After copying the overlay into the project root, reinstall editable package and run focused/full pytest before opening the production Review Console.
