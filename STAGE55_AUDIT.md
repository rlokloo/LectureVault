# Stage 5.5 Audit — Visual Resource Grounding

## Scope

Stage 5.5 adds visual grounding for PDF/PPTX resources without changing Stage 5 text parsing.

### Stage 5.5A — deterministic/local

- PDF page rendering with PyMuPDF.
- PPTX slide rendering with Microsoft PowerPoint COM on Windows when available.
- LibreOffice headless PPTX→PDF fallback.
- PPTX structural inspection with `python-pptx`.
- PDF image/vector-drawing inspection.
- Visual importance classification:
  - `TEXT_ONLY`
  - `TEXT_HEAVY`
  - `VISUAL_RELEVANT`
  - `VISUAL_CRITICAL`
- Per-page/slide PNG + SHA-256 + provenance.
- SQLite schema v4 tables `resource_visuals` and `resource_visual_analyses`.
- Reuse/idempotency based on resource version.

### Stage 5.5B — optional multimodal AI

- GPT-5.6 Terra image input through Responses API.
- Only opt-in visuals are sent to the API.
- Default threshold is `VISUAL_RELEVANT`.
- Structured JSON output with conservative numeric handling.
- Extracted slide/page text accompanies the image as context.
- `store=false` for API responses.
- Local JSON analysis artifact and DB cache.
- Token usage and estimated cost recorded.

## Safety / grounding rules

- AI visual interpretation is evidence about the slide/page, not evidence of what the professor said.
- Exact numeric values must only be included when clearly readable; otherwise omitted or marked low confidence.
- Rendering never mutates the original PDF/PPTX.
- Stage 5 text blocks remain separately preserved.

## Automated validation

Development environment result: `48 passed`.

Additional smoke checks:

- Real PPTX chart rendered through LibreOffice fallback.
- Existing Stage 5 schema migrated v3→v4 without changing course/resource/block row counts.

## User acceptance

1. `pytest -ra` passes.
2. `lecturevault init` migrates DB to schema v4.
3. `ground-visuals` renders actual TSDA PDF/PPTX resources.
4. PPTX prefers `powerpoint-com` on the user's Windows machine when Microsoft PowerPoint is available.
5. Rendered PNGs visually match source slides/pages.
6. ACF/PACF/plot/diagram slides are classified `VISUAL_RELEVANT` or `VISUAL_CRITICAL` at a useful rate.
7. Second `ground-visuals` run reuses results.
8. Optional `analyze-visuals --max-visuals 2` returns sensible grounded visual descriptions.
9. Second identical AI analysis reuses cached results and makes no new request.
