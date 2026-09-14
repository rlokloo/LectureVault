# LectureVault Stage 6.2 — LLM-assisted Semantic Lexicon Routing

This is an incremental overlay for the verified LectureVault 0.10.4 working tree.

## Safety / scope

- Does **not** include or overwrite `config/app.yaml`.
- Does **not** modify the production SQLite schema.
- Does **not** rerun STT or Vision.
- LLM semantic routing is opt-in by default.
- Existing deterministic candidate extraction, quality gate, resource provenance, PRIMARY binding, and cache contracts remain in place.
- OpenAI Responses API calls use `store=False`.
- Semantic results are cached locally by content fingerprint under `data/lexicon/semantic_routing/`.

## Apply

From the LectureVault repository root in Git Bash, extract this ZIP over the working tree, then run:

```bash
source .venv/Scripts/activate
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version: `0.11.0`.

The assistant-side Linux verification result was `145 passed, 1 skipped`; the skip is the Windows/PySide6 GUI test unavailable in that environment. Since the user's pre-patch Windows baseline was `141 passed`, the expected Windows result is `146 passed`, but only the user's actual run can verify that.

## First production semantic-routing acceptance run

Keep the current L01 PRIMARY bindings in place and run:

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01 \
  --limit 40 \
  --keyword-limit 40 \
  --semantic-router llm \
  --semantic-strict \
  --audit-json "logs/stage62_llm_primary_$(date +%Y%m%d_%H%M%S).json"
```

Run the same command a second time with a new audit filename. The second run should report `semantic_cache_hit=true` and `semantic_estimated_cost_usd=0.000000` because it reuses the local cache.

Do **not** add `--semantic-force` during the cache-reuse acceptance test. `--semantic-force` intentionally bypasses the local cache and makes a fresh API request.

## Semantic policy

The hybrid ordering is:

1. deterministic lecture context level: exact > overlap > none
2. LLM semantic relevance: HIGH > MEDIUM > LOW > REJECT
3. deterministic overlap strength
4. PRIMARY tie-break
5. filename/week heuristic
6. deterministic score

The LLM may choose a canonical surface only among supplied candidates. A deterministic provenance guard accepts a cross-term canonical mapping only for morphology-equivalent terms or same-resource-block containment, preventing unrelated concepts from being merged even if the model proposes it.
