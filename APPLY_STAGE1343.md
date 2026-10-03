# Apply Stage 13.4.3 — Conversational Grounding Hardening

Baseline: Stage 13.4.2 PASS (`LectureVault 0.29.0`, schema v22).

This patch is additive at the application layer and does not require a database migration.

After overlaying the files:

```bash
python -m pip install -e .
pytest -q \
  tests/test_stage1341_session_foundation.py \
  tests/test_stage1342_followup_resolver.py \
  tests/test_stage1343_conversational_hardening.py
pytest -q
```

Expected version/schema:

```text
lecturevault = 0.30.0
schema = 22
```

Stage 13.4.3 acceptance requires:
- deterministic lecture follow-ups can resolve with zero resolver-provider calls;
- deterministic comparison follow-ups preserve prior lecture/topic attribution;
- clarification responses after `FOLLOWUP_UNRESOLVED` recover safely without treating prior answer text as evidence;
- failed/unresolved turns do not enter the normal completed-turn referent chain;
- prior assistant answer/citation text is absent from resolver context snapshots;
- exact-repeat deterministic follow-ups preserve new immutable turns while reusing grounded-Q&A results;
- session close and all Stage 13.2–13.4.2 grounding contracts remain unchanged.
