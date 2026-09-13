# LectureVault Stage 4.1 Hotfix

Fixes GPT-Transcribe response format compatibility discovered by the live API.

## Apply

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
unzip -o /c/Users/kimjy/Downloads/LectureVault_stage41_patch_v1.zip -d .
pip install -e ".[dev]"
pytest -ra
```

Expected package version: `0.6.1`.

## Retry the failed lecture

```bash
lecturevault transcribe \
  --lecture-id TSDA-2026F-20260910-L01 \
  --retry
```
