# Stage 11.2.2 Windows CRLF Hotfix

Applies on top of the Stage 11.2.2 0.18.4 / schema v17 candidate.
No schema or package-version change is introduced.

## Fix
- Canonicalize CRLF/CR/LF only for managed-block integrity hashes and semantic equality checks.
- Preserve full file bytes and user-owned content outside the managed block.
- Keep actual managed-content tamper detection strict.
- Add a cross-platform CRLF regression test.

## Git Bash apply
From `/c/Users/kimjy/Desktop/LectureVault`:

```bash
unzip -o LectureVault_stage1122_windows_crlf_hotfix_overlay.zip
cp -a LectureVault_stage1122_windows_crlf_hotfix_overlay/. ./
rm -rf LectureVault_stage1122_windows_crlf_hotfix_overlay
```

Then run:

```bash
pytest -q \
  tests/test_stage11_obsidian_publication.py \
  tests/test_stage112_concept_knowledge_graph.py \
  tests/test_stage1121_relation_endpoint_hardening.py \
  tests/test_stage1122_graph_projection_hardening.py
```

Only after focused tests pass, run `pytest -q`.
