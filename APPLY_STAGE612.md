# LectureVault Stage 6.1.2 overlay patch

Target: LectureVault 0.10.3 (Stage 6.1.1 v3)
Result: LectureVault 0.10.4

## Purpose

This patch makes PRIMARY-resource routing context-aware.

Before this patch, any eligible term appearing in a bound PRIMARY resource received a hard PRIMARY tier and could outrank a term that was actually observed in the lecture transcript/query. That allowed overview/list terms such as `Hidden Markov models` to leapfrog transcript-exact terms such as `Least Squares`.

After this patch:

1. transcript/query exact context is the strongest hard routing signal;
2. transcript/query overlap is next, ordered by overlap strength;
3. PRIMARY is a tie-break within the same context strength and remains stronger than filename/week heuristics;
4. PRIMARY-only terms cannot outrank any transcript/query exact or overlap match;
5. PRIMARY-only evidence still receives a bounded score bonus so a manual binding remains useful when transcript context is absent.

No lexicon extraction/quality rules are changed. The Stage 6.1.1 v3 lexicon build (`stage611-v3`) remains valid and does not need to be rebuilt solely for this patch.

## Files changed

- `pyproject.toml`
- `src/lecturevault/__init__.py`
- `src/lecturevault/app.py`
- `src/lecturevault/lexicon/models.py`
- `src/lecturevault/lexicon/router.py`
- `tests/test_stage611_quality_hardening.py`

No `.env`, `.venv`, config, database, audio, transcript, resource snapshot, or course file is included.

## Apply

Extract/copy this ZIP over the LectureVault repository root and allow these source/test files to be overwritten.

Then in Git Bash:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version: `0.10.4`.

The authoritative test result is the user's Windows / Python 3.11 environment. The patch adds two net regression cases compared with 0.10.3, so if the same Windows environment remains unchanged, 141 passed is expected; treat that number only as an expectation, not a pre-verified result.

## Production acceptance after tests

Do **not** rerun paid STT or Vision. Keep the two real L01 PRIMARY bindings currently under test and run:

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01 \
  --limit 40 \
  --keyword-limit 40 \
  --audit-json "logs/stage612_real_primary_$(date +%Y%m%d_%H%M%S).json"
```

Verify terminal output contains:

- `routing_policy_version=stage612-context-primary-v1`
- `primary_binding_count=2`

Key semantic expectations:

- transcript-exact terms such as `Least Squares`, `linear trend`, `Linear Trend Model`, `decomposition`, `Mean Square Error`, and `squared error` must appear before PRIMARY-only overview/list terms;
- `Hidden Markov models` must no longer leapfrog transcript/query context merely because it is in a PRIMARY deck;
- weak generic overlap such as `Box-Jenkins time series method` must rank below stronger overlap/exact context;
- PRIMARY still wins over a pure filename/week heuristic when context strength is otherwise equal.

Do not create `stage6-pass` until this production semantic audit and remaining GUI attachment acceptance are both confirmed.
