# LectureVault

LectureVault is a local-first bilingual AI lecture knowledge management system.
The current implementation baseline is **Stage 5 / package version 0.7.0**.

Implemented:

- Stage 0: configuration, SQLite, lecture identity, job state machine;
- Stage 1: Windows microphone recorder core and Lecture Markers;
- Stage 2: PySide6 Recorder GUI and microphone preflight;
- Stage 3: deterministic audio validation, quality analysis, VAD and chunking;
- Stage 3.5: existing audio import, immutable source preservation and canonical WAV;
- Stage 4: multilingual GPT-Transcribe with retry/cache and raw transcript artifacts;
- Stage 5: course-resource scanning, versioned preservation, parsing and provenance blocks.

## Runtime baseline

- Windows
- Git Bash
- Python 3.11
- SQLite
- Canonical notes: Obsidian (later rendering stage)

## Update / test

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
pip install -e ".[dev]"
pytest -ra
```

## Initialize / migrate database

```bash
lecturevault init
```

## Stage 5 — Resource ingestion

Put professor-provided materials under the configured course folder:

```text
courses/time_series_data_analysis/resources/
├── syllabus/         # PDF
├── lecture_slide/    # PDF / PPTX
├── lab_practice/     # IPYNB
├── reference/        # PDF / links.yaml / .url
└── assignment/       # IPYNB / CSV / XLSX / DOCX
```

Ingest the entire course context without week folders:

```bash
lecturevault ingest-resources \
  --course TSDA \
  --term 2026F
```

Inspect the registry:

```bash
lecturevault list-resources --course TSDA --term 2026F
lecturevault show-resource --resource-pk RESOURCE_PK
```

Parsed resources are stored as immutable/versioned source snapshots plus structured
JSON artifacts under `data/resources/`. PDF pages, PPTX slides, notebook cells,
DOCX paragraphs/tables and tabular previews retain provenance locators. External
reference URLs are registered but **not fetched from the web** in Stage 5.

See `APPLY_STAGE5.md` and `STAGE5_AUDIT.md` for the exact acceptance procedure.


## Stage 5.5 — Visual Resource Grounding

LectureVault can render PDF pages and PPTX slides into local PNG evidence, classify whether each page/slide is text-only or visually important, and optionally analyze selected visual evidence using a multimodal model.

```bash
lecturevault ground-visuals --course TSDA --term 2026F
lecturevault list-visuals --resource-pk <RESOURCE_PK>
lecturevault analyze-visuals --resource-pk <RESOURCE_PK> --min-importance VISUAL_CRITICAL --max-visuals 2
```

Multimodal analysis is intentionally opt-in. Original course files and rendered/analysis artifacts remain local; the selected rendered image is sent to the configured API only when `analyze-visuals` is explicitly run.
