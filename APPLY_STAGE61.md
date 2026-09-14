# Apply Stage 6.1 — Lecture Resource Binding + Lexicon Quality Gate

Stage 6.1 completes the Stage 6 production contract. It adds explicit PRIMARY
resource bindings for each lecture, a ChatGPT-like cumulative file picker in the
Recorder GUI, post-recording editing, and a stricter STT keyword quality gate.

## 1. Apply the patch

From Git Bash at the canonical repository root:

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate

unzip -o \
  /c/Users/kimjy/Downloads/LectureVault_stage61_patch_v1.zip \
  -d .

pip install -e ".[dev]"
```

## 2. Verify version and regression tests

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version:

```text
0.10.0
```

The patch was verified in the build environment as:

```text
62 passed
1 skipped  # PySide6 unavailable only in the isolated build environment
0 failed
```

The user's Windows environment has PySide6 installed. Based on the previous
Stage 6 baseline (55 passed, 0 skipped), the expected user result is:

```text
63 passed
0 skipped
0 failed
```

Always trust the actual pytest summary. If a test is skipped, `pytest -ra` must
show the skip reason explicitly.

## 3. Migrate SQLite schema

```bash
lecturevault init
```

Schema v5 -> v6 adds only:

```text
lecture_resource_bindings
```

Existing lectures, recordings, transcripts, resources, visuals, and lexicon
rows are preserved.

## 4. Rebuild the lexicon once

Stage 6.1 changes the deterministic extractor version to `stage61-v1`, so the
first build should be a new build rather than reuse the Stage 6 artifact.

```bash
lecturevault build-lexicon \
  --course TSDA \
  --term 2026F
```

Run the same command once more. The second run should report:

```text
reused=true
```

## 5. Re-check STT keyword quality

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01 \
  --keyword-limit 40
```

The Stage 6.1 quality gate should exclude or strongly reduce generic/noisy
candidates such as administrative words, malformed fragments, and suspicious
layout acronyms (for example `assignment`, `components`, `NO`, `FINAL`,
`TEAM`, `SERIES`). The broad Course Lexicon remains provenance-rich, while the
STT keyword list is intentionally stricter.

## 6. Test explicit binding on an existing lecture

Use one or more real course resource files. `--file` is repeatable and the files
may come from different directories.

```bash
lecturevault bind-resources \
  --lecture-id TSDA-2026F-20260910-L01 \
  --file "/c/path/to/lecture_slide.pptx" \
  --file "/d/another/path/lab.ipynb"
```

Inspect:

```bash
lecturevault list-lecture-resources \
  --lecture-id TSDA-2026F-20260910-L01
```

Selected resources are PRIMARY. Every other registered resource in the course
remains COURSE_CONTEXT implicitly.

Remove only a binding (the resource itself is not deleted):

```bash
lecturevault unbind-resource \
  --lecture-id TSDA-2026F-20260910-L01 \
  --resource-pk <RESOURCE_PK>
```

## 7. Test the Recorder GUI

```bash
lecturevault gui
```

The new `Current lecture resources` area must support:

- `+ Add Files...` -> native Windows multi-file picker;
- repeated Add operations from different directories without clearing earlier files;
- path de-duplication;
- `Remove Selected` -> only selected items removed;
- `Clear All` -> explicit confirmation required;
- full path shown as tooltip;
- files prepared through Stage 5 and Stage 5.5A before recording;
- selected files bound as PRIMARY immediately after recording starts;
- the same selection bound when importing an existing audio recording;
- `Manage Existing Lecture...` for post-recording add/remove editing.

New external resource files are snapshot-preserved and parsed. PDF/PPTX files
are visually grounded locally. If the course corpus changes, Stage 6.1 rebuilds
the lexicon once so the attachment can participate in subsequent routing.

## 8. Verify PRIMARY routing

After resources are bound, rerun:

```bash
lecturevault lexicon-keywords \
  --course TSDA \
  --term 2026F \
  --lecture-id TSDA-2026F-20260910-L01 \
  --keyword-limit 40
```

Terms grounded in the exact bound resource version should include a reason like:

```text
primary_resource=1
```

Routing priority is now:

```text
explicit PRIMARY resource evidence
> transcript context
> week/file-name heuristic
> course-wide context
```

## 9. Commit only after the smoke tests pass

Because Stage 6.1 was intentionally used to finish Stage 6 quality, use the
milestone tag `stage6-pass` after validating this patch:

```bash
git add .
git status

git commit -m "Complete Stage 6 lecture resource binding and lexicon quality gate"
git push origin main

git tag stage6-pass
git push origin stage6-pass
```

Do not commit `.env`, SQLite runtime DBs, audio, transcripts, actual professor
materials, resource snapshots, rendered slides, or private vault content.
