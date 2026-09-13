# Stage 5 Audit — Course Resource Ingestion

## Scope

Stage 5 creates a deterministic, provenance-preserving resource corpus for future
Course Lexicon, ambiguity grounding and RAG stages. It does **not** generate a
lexicon, embeddings, Lecture Notes, or retrieve web content.

## Data contract

Logical resource metadata remains in `resources`. Stage 5 schema v3 adds:

- `resource_versions`: immutable content/parser versions keyed by SHA-256;
- `resource_blocks`: searchable/provenance-preserving text blocks for a version.

Source snapshots are preserved under `data/resources/source/` and parsed JSON
artifacts under `data/resources/parsed/`.

## Parser contracts

- PDF: one text block per extractable page; page locator preserved.
- PPTX: one text block per non-empty slide; slide locator preserved.
- IPYNB: markdown/code/raw source cells; cell index/type preserved. Binary and rich
  outputs are not ingested in v1.
- DOCX: paragraphs and tables with paragraph/table locator.
- CSV/XLSX: schema/profile + bounded preview only. Full potentially-large datasets
  are not converted into LLM text.
- links.yaml / .url: URL registered as a link block; no network fetch.

## Safety / privacy

- Original course resource files are never edited.
- Runtime copies/artifacts are under ignored `data/` paths.
- Actual `courses/*/resources/*` files remain Git-ignored.
- External hyperlinks are not automatically downloaded.

## Reuse / versioning

An unchanged source SHA + parser version reuses the existing parsed artifact.
If a professor replaces a file at the same logical path with different content,
LectureVault creates a new `resource_versions` entry while preserving the prior
version.

## Automated verification performed during patch construction

- existing Stage 0–4.2 regression tests;
- PDF page extraction and locator;
- PPTX slide extraction and locator;
- IPYNB markdown/code cells;
- DOCX paragraphs/tables;
- CSV bounded profile/preview;
- XLSX sheet profile/preview;
- `reference/links.yaml` scanning;
- source preservation;
- structured JSON artifact creation;
- DB block persistence;
- unchanged-resource reuse;
- changed-file new version;
- CLI empty-corpus and sample-corpus smoke tests;
- schema v2 → v3 migration smoke test preserving an existing lecture row.

Build environment result:

```text
41 passed, 1 skipped
```

The skip was the pre-existing PySide6 GUI import test because PySide6 is not
installed in the isolated build environment. On the user's existing environment,
PySide6 is already installed, so the expected total is one additional PASS.

## Stage 5 PASS criteria on the user's machine

1. Package reports `0.7.0`.
2. Full pytest regression passes.
3. `lecturevault init` migrates the existing DB without losing prior data.
4. Real TSDA resources ingest with `failed_count=0`.
5. At least one PDF/PPTX/IPYNB resource shows correct provenance blocks.
6. Assignment tabular data is represented by schema/preview rather than full dump.
7. Reference link registry is registered without external download.
8. Second identical run reports reuse.
9. Private resources and parsed runtime data remain outside Git staging.
