# LectureVault 0.30.1 GUI logging maintenance

- SQLite schema remains v22; no migration is required.
- `lecturevault gui` uses the existing root logger with two sinks: Git Bash (`stderr`) and `<project_root>/logs/lecturevault.log`.
- Recorder GUI and worker-thread lifecycle events now emit structured INFO/ERROR records.
- Logs do not include API keys or provider secrets.

## Acceptance

```bash
python -m pip install -e .
lecturevault gui
```

Immediately after launch, Git Bash should show `Logging configured`, `Recorder GUI event loop starting`, and `Recorder GUI window initialized`. The same lines must appear in `logs/lecturevault.log`.

```bash
tail -n 40 logs/lecturevault.log
```
