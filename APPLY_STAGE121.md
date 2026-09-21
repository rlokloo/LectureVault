# Apply Stage 12.1

Stage 12.1 introduces the resumable E2E orchestrator.

After copying this overlay into the LectureVault project root, use Git Bash:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
```

Verify version/schema:

```bash
python - <<'PY'
import lecturevault
from lecturevault.db.schema import SCHEMA_VERSION
print("lecturevault =", lecturevault.__version__)
print("schema =", SCHEMA_VERSION)
PY
```

Expected code baseline: LectureVault `0.19.0`, schema `18`.

Do not run the production L01 pipeline until the focused and full pytest suites pass. `initialize_database()` performs the additive v17 -> v18 migration; back up `data/lecturevault.sqlite3` before the first production command.
