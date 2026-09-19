# Apply Stage 10.3 — Verification Resolution & Targeted Re-verification

Stage 10.3 upgrades LectureVault to **0.17.0 / schema v13**.

After overlaying this patch at the project root:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest tests/test_stage101_verification_foundation.py \
       tests/test_stage102_semantic_verification.py \
       tests/test_stage1021_semantic_policy_hardening.py \
       tests/test_stage1022_context_aware_grounding.py \
       tests/test_stage103_verification_resolution.py -q
pytest -ra
```

Back up the production SQLite DB before running `lecturevault init`; schema v13 is additive and creates the Stage 10.3 resolution tables.

Production workflow:

```bash
lecturevault plan-verification-resolution \
  --verification-run-pk <COMPLETED_STAGE1022_VERIFICATION_RUN_PK>

lecturevault list-verification-resolutions \
  --resolution-run-pk <RESOLUTION_RUN_PK>
```

For each unresolved proposal, explicitly apply/reject it. Examples:

```bash
lecturevault set-verification-resolution \
  --resolution-pk <RESOLUTION_PK> \
  --state APPLIED \
  --replacement-text "Evidence-bounded English summary." \
  --replacement-text-ko "근거 범위에 맞춘 한국어 요약."
```

```bash
lecturevault set-verification-resolution \
  --resolution-pk <RESOURCE_CONFLICT_RESOLUTION_PK> \
  --action KEEP_HOLD \
  --state APPLIED
```

or, only after an explicit human decision:

```bash
lecturevault set-verification-resolution \
  --resolution-pk <RESOURCE_CONFLICT_RESOLUTION_PK> \
  --action ACCEPT_RESOURCE_CONFLICT \
  --state APPLIED
```

After every proposal is `APPLIED` or `REJECTED`:

```bash
lecturevault reverify-resolution \
  --lecture-id TSDA-2026F-20260910-L01 \
  --resolution-run-pk <RESOLUTION_RUN_PK>
```

Only concept sections changed by content/mapping overrides are sent to the provider again. Unchanged concepts reuse their previous verification results with remapped note identities and preserved source-result provenance in the rationale.
