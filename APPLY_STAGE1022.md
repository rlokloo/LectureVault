# Apply Stage 10.2.2

Baseline: LectureVault 0.16.2 / schema v12 / Stage 10.2.1 applied.

Overlay changes:
- package 0.16.3; schema remains v12
- Stage 10.2.2 verifier contract/prompt/cache identity
- bounded within-segment Canonical verification context (default +/-320 chars)
- explicit speaker role/label metadata channel for claim grounding
- scope/taxonomy-safe PRIMARY relation (`SCOPE_OR_TAXONOMY_DIFFERENCE`)
- Stage 10.2.2 regression tests

No `lecturevault init` is required because there is no schema migration.

After copying the overlay contents to the project root:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest tests/test_stage101_verification_foundation.py tests/test_stage102_semantic_verification.py tests/test_stage1021_semantic_policy_hardening.py tests/test_stage1022_context_aware_grounding.py -q
pytest -ra
```

Then rerun the pinned L01 Stage 9 note:

```bash
lecturevault verify-note \\
  --lecture-id TSDA-2026F-20260910-L01 \\
  --note-run-pk noterun_de16f9f6e81d470facab125439a1a7c2
```
