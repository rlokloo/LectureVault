# Apply Stage 12.2.1 Hotfix 1

Purpose: preload the selected lecture's master audio in Review Console even when there are no pending ambiguity items, show the recorded duration immediately, and clarify that the lecture selector's status is the coarse source lifecycle rather than pipeline status.

Baseline remains:
- LectureVault 0.20.0
- SQLite schema v18

No database migration is required.

After copying the overlay into the LectureVault project root, run:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pytest -q tests/test_stage121_pipeline_orchestrator.py tests/test_stage1221_review_console.py tests/test_recorder_gui.py
pytest -q
git diff --check
```

Then reopen the production Review Console and verify that L01 shows approximately `00:24:28` total audio duration and that the Play button is enabled without selecting an ambiguity.
