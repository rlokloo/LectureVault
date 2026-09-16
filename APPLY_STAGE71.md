# Apply Stage 7.1 — Contract + Schema Foundation

Stage 7.1 upgrades LectureVault to package `0.12.0` and SQLite schema `7`.

It adds the persistence/integrity foundation only. It does **not** run ambiguity detection, call an LLM, re-run STT, or materialize a production Golden Transcript yet.

## Apply

From the LectureVault project root in Git Bash:

```bash
unzip -o LectureVault_stage71_contract_schema_overlay.zip
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version:

```text
0.12.0
```

Expected Windows regression count from the Stage 6.3 baseline:

```text
165 passed
```

The assistant-side Linux verification is expected to skip the PySide6 GUI module when PySide6 is unavailable.

## What Stage 7.1 adds

- SQLite schema v7;
- `transcript_ambiguities`;
- `ambiguity_candidates`;
- `ambiguity_evidence`;
- append-only `ambiguity_resolutions`;
- immutable/versioned `golden_transcript_versions`;
- Golden-to-resolution lineage table;
- write-once RAW transcript repository invariant;
- pure resolution-overlay application helper;
- deterministic RAW/resolution snapshot hashes;
- Stage 7 contract regression tests.

See `STAGE7_CONTRACT.md` and `STAGE71_AUDIT.md`.
