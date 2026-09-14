# LectureVault Stage 6.2.1 — Semantic Precision Gate

Version: 0.11.2
LLM policy: stage621-llm-semantic-v2
Hybrid routing policy: stage621-hybrid-semantic-v2
Default prompt version: stage621-semantic-v2

This is an incremental overlay for the verified LectureVault 0.11.1 working tree.

## Scope

Stage 6.2.1 keeps deterministic extraction, quality/acronym gating, provenance, PRIMARY bindings,
canonical merge guards, and local semantic cache. It changes only the lecture-specific semantic
judgment boundary and final semantic emission gate.

### Prompt precision changes

The LLM is explicitly instructed to optimize precision rather than recall and to answer the question:
"Is the speaker likely to say, explain, demonstrate, or actively use this term in THIS lecture?"

The prompt now distinguishes:
- transcript/query evidence
- PRIMARY resource evidence
- COURSE_CONTEXT background
- syllabus/future-week schedule evidence
- overview/list-only mentions
- assignment/tooling wording
- conceptually related but not actually taught terms

MEDIUM now requires a concrete current-lecture signal. Conceptual relatedness alone is insufficient.
When uncertain between MEDIUM and LOW, the model must choose LOW.

The prompt is passed through the Responses API `instructions` field; candidate/evidence JSON remains
in the user input payload.

### Emission gate

When LLM semantic routing succeeds:
- HIGH: selectable
- MEDIUM: selectable
- LOW: not emitted
- REJECT: not emitted

`--limit 40` is therefore a ceiling, not a target. The router does not backfill LOW terms merely to
reach 40 selections.

## Safety

- Does not include or overwrite `config/app.yaml`.
- Does not modify the production SQLite schema.
- Does not rerun STT or Vision.
- Does not add phrase-specific blacklists.
- LLM semantic routing remains opt-in unless user config explicitly enables it.
- OpenAI Responses calls continue to use `store=False` and Structured Outputs.
- Same-concept canonical proposals remain subject to deterministic provenance guards.

## Apply

From the LectureVault repository root in Git Bash:

```bash
source .venv/Scripts/activate
unzip -o LectureVault_stage621_semantic_precision_overlay.zip
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected version: `0.11.2`.

Assistant-side verification: `147 passed, 1 skipped`; the skipped test requires PySide6/Windows GUI.
The user's Windows result is authoritative.

## Production acceptance

Keep the current L01 PRIMARY bindings and run:

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01 \
  --limit 40 \
  --keyword-limit 40 \
  --semantic-router llm \
  --semantic-strict \
  --audit-json "logs/stage621_semantic_precision_$(date +%Y%m%d_%H%M%S).json"
```

Because the semantic policy/prompt fingerprint changed, the prior Stage 6.2 cache must not be reused;
the first Stage 6.2.1 run should make one new API request. A second identical run should hit the new
local cache.

Expected audit/terminal markers include:
- `routing_policy_version=stage621-hybrid-semantic-v2`
- `semantic_policy_version=stage621-llm-semantic-v2`
- `semantic_prompt_version=stage621-semantic-v2` (when app config does not override it)
- `semantic_emission_policy=HIGH_MEDIUM_ONLY`
- `selection_count` may be below 40
