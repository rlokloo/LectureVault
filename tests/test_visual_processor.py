from __future__ import annotations

from pathlib import Path

import pymupdf

from lecturevault.config import load_app_config, load_courses_config, ensure_runtime_directories
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.resources.processor import ResourceIngestionProcessor
from lecturevault.visual.processor import VisualGroundingProcessor


def _configs(root: Path):
    (root / "config").mkdir()
    app = root / "config/app.yaml"
    courses = root / "config/courses.yaml"
    app.write_text('''
app: {name: LectureVault, environment: test}
paths:
  data_dir: data
  courses_dir: courses
  logs_dir: logs
  db_path: data/lecturevault.sqlite3
logging: {level: INFO, file_name: test.log}
resource_ingestion:
  preserve_source_copies: true
  max_block_chars: 20000
  tabular_preview_rows: 5
  tabular_max_scan_rows: 100
  parser_version: stage5-v1
visual_grounding:
  render_pdf_dpi: 100
  render_pptx_width_px: 1200
''', encoding='utf-8')
    courses.write_text('''
courses:
  - code: TSDA
    slug: time_series_data_analysis
    term: 2026F
    name_ko: 시계열
    name_en: Time Series
    professor_id: N
    lectures_per_week: 2
    default_duration_min: 120
    total_weeks: 15
''', encoding='utf-8')
    return app, courses


def test_visual_processor_renders_pdf_and_reuses(tmp_path: Path):
    app_path, courses_path = _configs(tmp_path)
    app = load_app_config(app_path)
    courses = load_courses_config(courses_path)
    ensure_runtime_directories(app, courses)
    initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    for c in courses:
        repo.ensure_course(c)

    pdf = app.paths.courses_dir / "time_series_data_analysis/resources/lecture_slide/plot.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=800, height=450)
    page.insert_text((50, 50), "ACF plot")
    for x in range(100, 700, 20):
        page.draw_line((x, 350), (x, 150), color=(0, 0, 0), width=1)
    doc.save(pdf)
    doc.close()

    ingest = ResourceIngestionProcessor(app_config=app, repository=repo, courses=courses)
    ingested = ingest.ingest(course_code="TSDA", term="2026F")
    assert ingested.failed_count == 0

    processor = VisualGroundingProcessor(app_config=app, repository=repo, courses=courses)
    first = processor.ground(course_code="TSDA", term="2026F")
    assert first.failed_count == 0
    assert first.visual_count == 1
    assert first.reused_count == 0
    course = repo.get_course("TSDA", "2026F")
    resource = repo.list_resources_for_course(course.course_pk)[0]
    visuals = repo.list_resource_visuals(resource_pk=resource.resource_pk)
    assert len(visuals) == 1
    assert Path(visuals[0].image_path).exists()

    second = processor.ground(course_code="TSDA", term="2026F")
    assert second.reused_count == 1
