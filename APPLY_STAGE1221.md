# Apply Stage 12.2.1

Stage 12.2.1 adds the standalone Review Console foundation.

Baseline after applying the overlay:

- LectureVault `0.20.0`
- SQLite schema `18` (no migration)

After copying the overlay into the project root, use Git Bash:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
```

Then run the focused and full test suites before opening the production Review Console.

Launch:

```bash
lecturevault review-console \
  --lecture-id TSDA-2026F-20260910-L01
```
