# Apply Stage 5 — Resource Ingestion

Stage 5 is an incremental patch for the canonical repository:

```text
C:\Users\kimjy\Desktop\LectureVault
```

Do not create a new repository or virtual environment.

## 1. Confirm Stage 4 is committed

```bash
cd /c/Users/kimjy/Desktop/LectureVault
source .venv/Scripts/activate
git status
```

The working tree should be clean before applying the patch.

## 2. Apply the patch

```bash
unzip -o \
  /c/Users/kimjy/Downloads/LectureVault_stage5_patch_v1.zip \
  -d .
```

## 3. Update dependencies

```bash
pip install -e ".[dev]"
```

New runtime parsers:

- `pypdf`
- `python-pptx`
- `openpyxl`
- `python-docx`

## 4. Verify package and tests

```bash
python -c "import lecturevault; print(lecturevault.__version__)"
pytest -ra
```

Expected package version:

```text
0.7.0
```

## 5. Migrate SQLite schema

```bash
lecturevault init
```

Stage 5 raises the schema version to **3** and adds only:

- `resource_versions`
- `resource_blocks`

Existing course, lecture, recording and transcript data are not deleted.

## 6. Place real course resources

No week folders are required.

```text
courses/time_series_data_analysis/resources/
├── syllabus/
├── lecture_slide/
├── lab_practice/
├── reference/
└── assignment/
```

Supported initial formats:

- syllabus: `.pdf`
- lecture slides: `.pdf`, `.pptx`
- labs: `.ipynb`
- reference: `.pdf`, `links.yaml`, `links.yml`, Windows `.url`
- assignment: `.ipynb`, `.csv`, `.xlsx`, `.docx`

Reference link registry example:

```yaml
- title: Statsmodels Time Series Analysis
  url: https://www.statsmodels.org/stable/tsa.html
```

Stage 5 records URLs only. It does not download external webpages.

## 7. Ingest

```bash
lecturevault ingest-resources \
  --course TSDA \
  --term 2026F
```

Expected summary shape:

```text
course=TSDA/2026F
resource_count=...
parsed_count=...
reused_count=0
failed_count=0
skipped_count=...
manifest_path=...
```

`PARSED_WITH_WARNING` is allowed for cases such as PDF pages with no extractable
text. `FAILED` is not a Stage 5 PASS result until the cause is reviewed.

## 8. Inspect

```bash
lecturevault list-resources \
  --course TSDA \
  --term 2026F
```

Then choose one `RESOURCE_PK` from each important resource type:

```bash
lecturevault show-resource \
  --resource-pk RESOURCE_PK
```

Verify locator examples such as:

```text
PDF_PAGE       {"page": 12}
PPTX_SLIDE     {"slide": 8}
NOTEBOOK_CODE  {"cell_index": 5, "cell_type": "code"}
DOCX_PARAGRAPH {"paragraph": 3}
TABLE_SCHEMA   {"sheet": "train"}
```

## 9. Reuse test

Run the same ingestion command again:

```bash
lecturevault ingest-resources \
  --course TSDA \
  --term 2026F
```

For unchanged resources, `reused=true` should appear and `reused_count` should
match the number of previously parsed resources.

## 10. Versioning test (optional but recommended)

Change or replace one non-sensitive test resource, then ingest again. That logical
resource should keep the same `resource_pk` but receive a new SHA/version and new
parsed artifact. Previous preserved source versions remain in `data/resources/source`.

## 11. Commit only after real-resource smoke testing

Before commit:

```bash
git status
```

`data/` and actual `courses/*/resources/*` remain ignored and must not be staged.

After PASS:

```bash
git add .
git status
git commit -m "Implement Stage 5 course resource ingestion"
git push origin main
git tag stage5-pass
git push origin stage5-pass
```
