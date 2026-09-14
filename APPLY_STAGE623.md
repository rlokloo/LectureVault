# Stage 6.2.3 — Evidence-Constrained Semantic Judgment

This overlay upgrades LectureVault from 0.11.3 to 0.11.4.

## Purpose

Prevent the optional LLM semantic router from promoting a lecture keyword from general domain knowledge when the supplied evidence does not establish that the term belongs to the current lecture.

## Main contract

- Prompt operates as a closed evidence world.
- `deterministic.evidence_scope` is supplied for every eligible candidate.
- `course_context_only=true` means no transcript/query signal and no PRIMARY support.
- Course-context-only candidates cannot be emitted as HIGH/MEDIUM hints.
- This is a general evidence-availability invariant, not a term blacklist.
- Existing Stage 6.2.2 safe canonical-family behavior remains intact.

## Apply from Git Bash

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
unzip -o LectureVault_stage623_evidence_constrained_semantic_overlay.zip
python -m pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected version: `0.11.4`.
