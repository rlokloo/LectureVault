from __future__ import annotations

from datetime import date
import json
from pathlib import Path

from lecturevault.config import ensure_runtime_directories, load_app_config, load_courses_config
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.resources.binding import LectureResourceBindingService


def _configs(root: Path):
    (root / "config").mkdir()
    app = root / "config" / "app.yaml"
    courses = root / "config" / "courses.yaml"
    app.write_text(
        """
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
visual_grounding:
  render_pdf_dpi: 120
  render_pptx_width_px: 800
""",
        encoding="utf-8",
    )
    courses.write_text(
        """
courses:
  - code: TSDA
    slug: time_series_data_analysis
    term: 2026F
    name_ko: 시계열
    name_en: Time Series
    professor_id: Professor N
    lectures_per_week: 2
    default_duration_min: 120
    total_weeks: 15
""",
        encoding="utf-8",
    )
    return app, courses


def test_binding_service_accumulates_external_resources_and_preserves_exact_version(tmp_path: Path):
    app_path, courses_path = _configs(tmp_path)
    app = load_app_config(app_path)
    courses = load_courses_config(courses_path)
    ensure_runtime_directories(app, courses)
    initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    for cfg in courses:
        repo.ensure_course(cfg)

    a = tmp_path / "folder_a" / "a.ipynb"
    b = tmp_path / "folder_b" / "b.ipynb"
    a.parent.mkdir(); b.parent.mkdir()
    payload_a = {"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": [{"cell_type": "markdown", "metadata": {}, "source": ["Autocorrelation Function (ACF)"], "outputs": []}]}
    payload_b = {"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": [{"cell_type": "markdown", "metadata": {}, "source": ["Ordinary Least Squares (OLS)"], "outputs": []}]}
    a.write_text(json.dumps(payload_a), encoding="utf-8")
    b.write_text(json.dumps(payload_b), encoding="utf-8")

    service = LectureResourceBindingService(app_config=app, repository=repo, courses=courses)
    prepared = service.prepare_files(course_code="TSDA", term="2026F", paths=[a, b])
    assert len(prepared) == 2
    assert all(item.resource_type == "LECTURE_ATTACHMENT" for item in prepared)
    assert all(Path(repo.get_resource_version(item.version_pk).preserved_path).exists() for item in prepared)

    lecture, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1, lecture_date=date(2026, 9, 10)
    )
    bindings = service.bind_prepared(lecture_id=lecture.lecture_id, prepared=prepared)
    assert len(bindings) == 2
    listed = service.list_bound(lecture.lecture_id)
    assert {item.binding.version_pk for item in listed} == {item.version_pk for item in prepared}

    assert service.unbind(lecture_id=lecture.lecture_id, resource_pk=prepared[0].resource_pk)
    assert len(service.list_bound(lecture.lecture_id)) == 1


def test_binding_service_reuses_same_bytes_from_different_path(tmp_path: Path):
    app_path, courses_path = _configs(tmp_path)
    app = load_app_config(app_path); courses = load_courses_config(courses_path)
    ensure_runtime_directories(app, courses); initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    for cfg in courses: repo.ensure_course(cfg)

    content = json.dumps({"nbformat": 4, "cells": [{"cell_type": "markdown", "source": ["ARIMA"], "outputs": []}]})
    a = tmp_path / "a" / "same.ipynb"; b = tmp_path / "b" / "copy.ipynb"
    a.parent.mkdir(); b.parent.mkdir(); a.write_text(content); b.write_text(content)
    service = LectureResourceBindingService(app_config=app, repository=repo, courses=courses)
    one = service.prepare_files(course_code="TSDA", term="2026F", paths=[a])[0]
    two = service.prepare_files(course_code="TSDA", term="2026F", paths=[b])[0]
    assert two.reused
    assert one.resource_pk == two.resource_pk
    assert one.version_pk == two.version_pk


def test_binding_updated_existing_course_path_preserves_resource_type(tmp_path: Path):
    app_path, courses_path = _configs(tmp_path)
    app = load_app_config(app_path); courses = load_courses_config(courses_path)
    ensure_runtime_directories(app, courses); initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    for cfg in courses: repo.ensure_course(cfg)
    course = repo.get_course("TSDA", "2026F")

    path = app.paths.courses_dir / "time_series_data_analysis" / "resources" / "lab_practice" / "lab.ipynb"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"nbformat": 4, "cells": [{"cell_type": "markdown", "source": ["ACF"], "outputs": []}]}), encoding="utf-8")
    processor = __import__("lecturevault.resources.processor", fromlist=["ResourceIngestionProcessor"]).ResourceIngestionProcessor(app_config=app, repository=repo, courses=courses)
    processor.ingest(course_code="TSDA", term="2026F")
    existing = repo.get_resource_by_path(course_pk=course.course_pk, file_path_or_url=str(path.resolve()))
    assert existing.resource_type == "LAB_PRACTICE"

    path.write_text(json.dumps({"nbformat": 4, "cells": [{"cell_type": "markdown", "source": ["PACF changed"], "outputs": []}]}), encoding="utf-8")
    service = LectureResourceBindingService(app_config=app, repository=repo, courses=courses)
    prepared = service.prepare_files(course_code="TSDA", term="2026F", paths=[path])[0]
    refreshed = repo.get_resource(prepared.resource_pk)
    assert refreshed.resource_type == "LAB_PRACTICE"


def test_binding_persists_across_service_reopen_and_unbind_all_preserves_source_and_transcript(tmp_path: Path):
    app_path, courses_path = _configs(tmp_path)
    app = load_app_config(app_path)
    courses = load_courses_config(courses_path)
    ensure_runtime_directories(app, courses)
    initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    for cfg in courses:
        repo.ensure_course(cfg)

    source = tmp_path / "external" / "historical.ipynb"
    source.parent.mkdir()
    source.write_text(
        json.dumps({
            "nbformat": 4,
            "nbformat_minor": 5,
            "metadata": {},
            "cells": [{
                "cell_type": "markdown",
                "metadata": {},
                "source": ["Least Squares Estimation"],
                "outputs": [],
            }],
        }),
        encoding="utf-8",
    )

    lecture, _ = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=7,
        lecture_date=date(2026, 9, 10),
    )
    raw_before = repo.replace_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
        segments=[{
            "segment_id": "C0001",
            "start_sec": 0.0,
            "end_sec": 3.0,
            "text": "raw transcript must not change",
            "language": "en",
        }],
    )

    service = LectureResourceBindingService(app_config=app, repository=repo, courses=courses)
    prepared = service.prepare_files(course_code="TSDA", term="2026F", paths=[source])
    assert len(prepared) == 1
    bound = service.bind_prepared(lecture_id=lecture.lecture_id, prepared=prepared)
    assert len(bound) == 1

    item = prepared[0]
    version_before = repo.get_resource_version(item.version_pk)
    assert version_before is not None
    preserved = Path(version_before.preserved_path)
    assert preserved.exists()
    preserved_bytes = preserved.read_bytes()
    blocks_before = repo.list_resource_blocks(version_pk=item.version_pk)
    assert blocks_before

    reopened_repo = LectureVaultRepository(app.paths.db_path)
    reopened = LectureResourceBindingService(
        app_config=app,
        repository=reopened_repo,
        courses=courses,
    )
    listed = reopened.list_bound(lecture.lecture_id)
    assert len(listed) == 1
    assert listed[0].binding.version_pk == item.version_pk
    assert listed[0].version.sha256 == item.sha256

    assert reopened.unbind_all(lecture_id=lecture.lecture_id) == 1
    assert reopened.list_bound(lecture.lecture_id) == ()

    assert reopened_repo.get_resource(item.resource_pk) is not None
    version_after = reopened_repo.get_resource_version(item.version_pk)
    assert version_after is not None
    assert Path(version_after.preserved_path).read_bytes() == preserved_bytes
    assert reopened_repo.list_resource_blocks(version_pk=item.version_pk) == blocks_before
    raw_after = reopened_repo.list_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
    )
    assert [(s.segment_id, s.start_sec, s.end_sec, s.text, s.language) for s in raw_after] == [
        (s.segment_id, s.start_sec, s.end_sec, s.text, s.language) for s in raw_before
    ]
