# LectureVault Stage 4.2 Hotfix

This incremental patch fixes JSON serialization of OpenAI SDK transcription response objects.

## Root cause

`gpt-transcribe` JSON responses may expose `languages` as SDK model objects (`TranscriptionLanguage`) rather than plain strings. Stage 4.1 stored those objects in `raw_metadata`, causing `json.dumps()` to fail after a successful HTTP 200 transcription.

## Fix

- Extract language codes from `TranscriptionLanguage.code`.
- Convert SDK/Pydantic metadata to JSON-native dict/list/string/number/bool/null values before cache persistence.
- Preserve usage metadata when serializable.
- Add a regression test that simulates SDK language objects and verifies `json.dumps()` succeeds.
- Package version: 0.6.2.

## Apply

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
unzip -o /c/Users/kimjy/Downloads/LectureVault_stage42_patch_v1.zip -d .
pip install -e ".[dev]"
pytest -ra
```

Then retry the failed lecture:

```bash
lecturevault transcribe \
  --lecture-id TSDA-2026F-20260910-L01 \
  --retry
```
