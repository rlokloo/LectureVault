# LectureVault Stage 6.1.1 v2 — Overlay Patch

This ZIP is an **overlay patch** for the currently validated Stage 6.1.1 v1 tree
(`lecturevault 0.10.1`). Copy the ZIP contents into the LectureVault project root and allow
existing files to be replaced.

## Scope

This patch does not change the database schema and does not include or overwrite:

- `config/`
- `.env`
- `.venv/`
- `.git/`
- `data/`
- course resources, audio, transcripts, or Obsidian content

Changed project files:

- `pyproject.toml`
- `src/lecturevault/__init__.py`
- `src/lecturevault/lexicon/acronyms.py`
- `src/lecturevault/lexicon/extract.py`
- `src/lecturevault/lexicon/quality.py`
- `src/lecturevault/lexicon/router.py`
- `tests/test_stage611_quality_hardening.py`

New package / policy identifiers:

- package: `0.10.2`
- extractor: `stage611-v2`
- acronym policy: `stage611-acronym-v2`
- quality policy: `stage611-quality-v2`
- routing audit schema: `stage611-routing-audit-v2`

## Apply and test — Git Bash

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

On the user's Windows/Python 3.11 environment, the expected package version is `0.10.2`.
The prior validated suite was 123 passed; this patch adds 11 regression cases, so 134 passed
is expected if the same GUI dependencies remain available.

## Production-data validation

No STT or paid Vision call is required.

```bash
lecturevault build-lexicon \
  --course TSDA \
  --term 2026F

lecturevault build-lexicon \
  --course TSDA \
  --term 2026F

lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01 \
  --limit 40 \
  --keyword-limit 40 \
  --audit-json "logs/stage611_v2_keyword_audit_$(date +%Y%m%d_%H%M%S).json"
```

The first build should create a new `stage611-v2` fingerprint/build. The second unchanged
build should report `reused=true` with the same build/input hash.

Release remains blocked until the real TSDA audit is reviewed. Do not create `stage6-pass`
from automated tests alone.
