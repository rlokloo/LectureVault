# Apply Stage 7.4 — Human Review + Resolved Transcript View

Stage 7.4 adds an append-only human review lifecycle and a resolved transcript view over immutable RAW transcript segments.

## Apply

From the LectureVault project root in Git Bash:

```bash
unzip -o LectureVault_stage74_review_overlay.zip
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version:

```text
0.12.4
```

SQLite schema remains:

```text
SCHEMA_VERSION = 7
```

## Review queue

```bash
lecturevault review-ambiguities \
  --lecture-id TSDA-2026F-20260910-L01
```

Default queue shows current-detector ambiguities that still need human attention. Optional flags:

```bash
--include-auto
--include-manual
```

`--include-auto` exposes AUTO_RESOLVED items for optional human override. `--include-manual` shows already manually decided items.

## Manual acceptance

Accept a verified candidate:

```bash
lecturevault accept-resolution \
  --ambiguity-pk <AMBIGUITY_PK> \
  --candidate-pk <CANDIDATE_PK> \
  --reason "Verified against audio."
```

Or record human-verified custom text when no existing candidate is correct:

```bash
lecturevault accept-resolution \
  --ambiguity-pk <AMBIGUITY_PK> \
  --resolved-text "<HUMAN_VERIFIED_TEXT>" \
  --reason "Verified against audio."
```

This appends `MANUALLY_ACCEPTED`; it never rewrites RAW.

## Manual rejection

```bash
lecturevault reject-resolution \
  --ambiguity-pk <AMBIGUITY_PK> \
  --reason "Keep RAW after audio review."
```

This appends `MANUALLY_REJECTED`. The resolved view then uses the original RAW span.

## Resolved transcript view

```bash
lecturevault show-resolved-transcript \
  --lecture-id TSDA-2026F-20260910-L01 \
  --audit-json "logs/stage74_resolved_$(date +%Y%m%d_%H%M%S).json"
```

The view is computed as:

```text
immutable RAW + latest current accepted overlays
```

Applied current statuses:

- `AUTO_RESOLVED`
- `MANUALLY_ACCEPTED`

RAW-preserving current statuses:

- `REVIEW_REQUIRED`
- `UNRESOLVED`
- `MANUALLY_REJECTED`
- detected/candidate-ready ambiguities with no resolution yet

Stage 7.4 does not create a Golden Transcript artifact. Stage 7.5 will freeze this resolved view into an immutable/versioned Golden Transcript.
