# Apply Stage 12.2.3

Stage 12.2.3 adds the side-effect-free publication Preview tab and refactors Obsidian publication preparation so Preview and Publish share validation/rendering logic.

After copying the overlay into the LectureVault project root, use Git Bash:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest -q
```

Expected code baseline: LectureVault `0.22.0`, schema `18`. No schema migration is required.
