# Apply Stage 5.5 — Visual Resource Grounding

Apply this patch on top of the committed Stage 5 repository.

## Git Bash

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate

git status

unzip -o \
  /c/Users/kimjy/Downloads/LectureVault_stage55_patch_v1.zip \
  -d .

pip install -e ".[dev]"
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
lecturevault init
```

Expected LectureVault version: `0.8.0`.

## Deterministic visual grounding

```bash
lecturevault ground-visuals --course TSDA --term 2026F
```

Inspect one resource:

```bash
lecturevault list-visuals --resource-pk <RESOURCE_PK>
lecturevault show-visual --visual-pk <VISUAL_PK>
```

Run the same grounding command again. Unchanged PDF/PPTX resources should be reused.

## Optional multimodal AI analysis

Start conservatively with one resource and at most two high-value visuals:

```bash
lecturevault analyze-visuals \
  --resource-pk <RESOURCE_PK> \
  --min-importance VISUAL_CRITICAL \
  --max-visuals 2
```

Once the output looks correct, use `VISUAL_RELEVANT` if desired.

The AI stage is opt-in and may incur OpenAI API charges.
