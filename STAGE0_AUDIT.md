# Stage 0 Audit

Stage 0 scope:
- project/config bootstrap
- runtime directory contract
- SQLite schema v1
- repository layer
- Lecture ID generation
- Job State Machine + event audit trail
- retry entry point for failed/blocked jobs
- artifact registration primitive
- logging
- unit tests

Recorder, audio processing, STT, resource parsing, ambiguity resolution, note generation, verification, and Obsidian rendering are intentionally NOT implemented in Stage 0.

Acceptance command:

```powershell
pytest
lecturevault init
lecturevault list-courses
lecturevault create-lecture --course TSDA --term 2026F --sequence 1 --date YYYY-MM-DD
```
