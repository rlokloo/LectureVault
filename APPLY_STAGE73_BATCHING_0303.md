# LectureVault 0.30.3 — Stage 7.3 Batched Ambiguity Resolver

## Scope

This maintenance hotfix addresses real-lecture Stage 7.3 failures where one large structured response omitted some detected ambiguities. It does not change SQLite schema v22 and does not rerun STT.

## Behavior

- Deterministic maximum batch size: `ambiguity_resolution.max_ambiguities_per_request` (default `8`).
- Strict per-batch completeness validation remains mandatory.
- Validation failures retry only the failed batch (`validation_retries=1` by default).
- Validated batch responses are cached independently.
- If any later batch still fails, no ambiguity-resolution DB rows are persisted.
- Re-running or resuming reuses valid batch caches and calls the provider only for unresolved batches.
- A redundant final full-set validation rejects missing or duplicate decisions before persistence.
- Pipeline provider-call accounting reports the exact number of semantic calls, including validation retries.

## Apply

After overlaying the patch:

```bash
python -m pip install -e .
```

Expected package/schema:

```text
lecturevault = 0.30.3
schema = 22
```

Focused regression:

```bash
pytest -q \
  tests/test_stage73_semantic_resolver.py \
  tests/test_stage77_code_identifier.py \
  tests/test_stage121_pipeline_orchestrator.py \
  tests/test_config.py
```

Then run the full suite with `pytest -q`.

## Resume the failed L02 pipeline

Do not retranscribe L02. After validation, resume the existing failed pipeline run if its PK is known; otherwise rerun `run-pipeline` for the same lecture and stop point. Completed audio/transcription artifacts are identity-checked and reused.
