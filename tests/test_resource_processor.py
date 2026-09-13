from __future__ import annotations

import json
from pathlib import Path

from lecturevault.config import load_app_config, load_courses_config, ensure_runtime_directories
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.resources.processor import ResourceIngestionProcessor


def _write_configs(root: Path) -> tuple[Path, Path]:
    (root / 'config').mkdir()
    app = root / 'config' / 'app.yaml'
    courses = root / 'config' / 'courses.yaml'
    app.write_text('''
app:
  name: LectureVault
  environment: test
paths:
  data_dir: data
  courses_dir: courses
  logs_dir: logs
  db_path: data/lecturevault.sqlite3
logging:
  level: INFO
  file_name: test.log
resource_ingestion:
  preserve_source_copies: true
  max_block_chars: 20000
  tabular_preview_rows: 2
  tabular_max_scan_rows: 100
  parser_version: stage5-v1
''', encoding='utf-8')
    courses.write_text('''
courses:
  - code: TSDA
    slug: time_series_data_analysis
    term: 2026F
    name_ko: 시계열데이터분석및실습
    name_en: Time Series Data Analysis and Practice
    professor_id: Professor N
    lectures_per_week: 2
    default_duration_min: 120
    total_weeks: 15
''', encoding='utf-8')
    return app, courses


def test_processor_ingests_and_reuses_structured_resources(tmp_path: Path):
    app_path, courses_path = _write_configs(tmp_path)
    app = load_app_config(app_path)
    courses = load_courses_config(courses_path)
    ensure_runtime_directories(app, courses)
    initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    for course in courses:
        repo.ensure_course(course)

    course_root = app.paths.courses_dir / 'time_series_data_analysis' / 'resources'
    (course_root / 'lab_practice' / 'lab.ipynb').write_text(json.dumps({
        'nbformat': 4, 'nbformat_minor': 5, 'metadata': {},
        'cells': [{'cell_type': 'markdown', 'metadata': {}, 'source': ['Stationarity'], 'outputs': []}],
    }), encoding='utf-8')
    (course_root / 'assignment' / 'data.csv').write_text('date,value\n2026-01-01,1\n', encoding='utf-8')
    (course_root / 'reference' / 'links.yaml').write_text(
        '- title: Reference\n  url: https://example.com/time-series\n', encoding='utf-8'
    )

    processor = ResourceIngestionProcessor(app_config=app, repository=repo, courses=courses)
    first = processor.ingest(course_code='TSDA', term='2026F')
    assert first.failed_count == 0
    assert first.parsed_count == 3
    assert first.reused_count == 0
    assert first.manifest_path.exists()

    course = repo.get_course('TSDA', '2026F')
    resources = repo.list_resources_for_course(course.course_pk)
    assert len(resources) == 3
    assert sum(len(repo.list_resource_blocks(resource_pk=r.resource_pk)) for r in resources) >= 4
    for resource in resources:
        version = repo.get_latest_resource_version(resource.resource_pk)
        assert version is not None
        assert version.parse_status in {'PARSED', 'PARSED_WITH_WARNING'}
        assert version.parsed_artifact_path and Path(version.parsed_artifact_path).exists()

    second = processor.ingest(course_code='TSDA', term='2026F')
    assert second.failed_count == 0
    assert second.reused_count == 3


def test_processor_creates_new_version_when_file_changes(tmp_path: Path):
    app_path, courses_path = _write_configs(tmp_path)
    app = load_app_config(app_path)
    courses = load_courses_config(courses_path)
    ensure_runtime_directories(app, courses)
    initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    for course in courses:
        repo.ensure_course(course)

    path = app.paths.courses_dir / 'time_series_data_analysis' / 'lab_practice-does-not-exist'
    actual = app.paths.courses_dir / 'time_series_data_analysis' / 'resources' / 'lab_practice' / 'lab.ipynb'
    actual.write_text(json.dumps({'nbformat': 4, 'cells': [{'cell_type': 'markdown', 'source': ['ACF'], 'outputs': []}]}), encoding='utf-8')
    processor = ResourceIngestionProcessor(app_config=app, repository=repo, courses=courses)
    processor.ingest(course_code='TSDA', term='2026F')
    actual.write_text(json.dumps({'nbformat': 4, 'cells': [{'cell_type': 'markdown', 'source': ['PACF changed'], 'outputs': []}]}), encoding='utf-8')
    second = processor.ingest(course_code='TSDA', term='2026F')
    assert second.reused_count == 0
    course = repo.get_course('TSDA', '2026F')
    resource = repo.list_resources_for_course(course.course_pk)[0]
    blocks = repo.list_resource_blocks(resource_pk=resource.resource_pk)
    assert any('PACF changed' in block.text for block in blocks)
