from __future__ import annotations

import json
from pathlib import Path

from lecturevault.config import load_app_config, load_courses_config, ensure_runtime_directories
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.lexicon.processor import CourseLexiconProcessor


def _write_configs(root: Path) -> tuple[Path, Path]:
    (root / "config").mkdir()
    app = root / "config" / "app.yaml"
    courses = root / "config" / "courses.yaml"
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
course_lexicon:
  extractor_version: stage6-v1
  max_ngram: 4
  min_score: 3.5
  min_occurrences: 1
  max_terms: 100
  include_visual_analysis: true
  keyword_limit: 20
''', encoding="utf-8")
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
''', encoding="utf-8")
    return app, courses


def test_processor_builds_grounded_lexicon_and_reuses(tmp_path: Path):
    app_path, courses_path = _write_configs(tmp_path)
    app = load_app_config(app_path)
    courses = load_courses_config(courses_path)
    ensure_runtime_directories(app, courses)
    initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    course = repo.ensure_course(courses[0])

    resource = repo.ensure_resource(
        course_pk=course.course_pk,
        resource_type="LECTURE_SLIDE",
        file_path_or_url=str(tmp_path / "W1+2_intro.pptx"),
        file_name="W1+2_intro.pptx",
        mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        sha256="a" * 64,
        parse_status="PARSED",
    )
    version = repo.create_resource_version(
        resource_pk=resource.resource_pk,
        sha256="a" * 64,
        preserved_path=None,
        file_size=100,
        parser_name="pptx",
        parser_version="stage5-v1",
        parse_status="PARSED",
        parsed_artifact_path=None,
        warning_count=0,
        indexed_at=None,
    )
    repo.replace_resource_blocks(
        version_pk=version.version_pk,
        resource_pk=resource.resource_pk,
        blocks=[{
            "block_id": "S0001",
            "ordinal": 0,
            "block_type": "PPTX_SLIDE",
            "locator": {"slide": 1},
            "text": "Autocorrelation Function (ACF) and stationarity are central in time series analysis. ACF appears again.",
            "metadata": {},
        }],
    )
    image = tmp_path / "slide.png"; image.write_bytes(b"png")
    visual = repo.replace_resource_visuals(
        version_pk=version.version_pk,
        resource_pk=resource.resource_pk,
        visuals=[{
            "visual_id": "S0001", "ordinal": 0, "locator": {"slide": 1},
            "image_path": image, "image_sha256": "b" * 64,
            "width_px": 100, "height_px": 80, "importance": "VISUAL_CRITICAL",
            "features": {"picture_count": 1}, "renderer": "test", "render_status": "RENDERED",
        }],
    )[0]
    output = tmp_path / "analysis.json"; output.write_text("{}")
    repo.create_resource_visual_analysis(
        visual_pk=visual.visual_pk, provider="openai", model="gpt-5.6-terra",
        prompt_version="v1", input_hash="c" * 64,
        output_json=json.dumps({
            "summary": "An ACF plot illustrating autocorrelation across lags.",
            "qualitative_observations": ["Autocorrelation decays with lag."],
            "labels": ["ACF"], "lecture_relevance": "Supports autocorrelation interpretation",
        }),
        output_path=output, input_tokens=10, output_tokens=10,
        estimated_cost=0.001, status="COMPLETED",
    )

    processor = CourseLexiconProcessor(app_config=app, repository=repo, courses=courses)
    first = processor.build(course_code="TSDA", term="2026F")
    assert first.reused is False
    assert first.term_count > 0
    assert first.visual_analysis_count == 1
    assert first.artifact_path.exists()
    terms = repo.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=first.build_pk)
    acf = next(item for item in terms if item.canonical_term.lower() == "autocorrelation function")
    assert acf.visual_support_count == 1
    assert any(a.alias == "ACF" for a in repo.list_course_lexicon_aliases(acf.term_pk))

    second = processor.build(course_code="TSDA", term="2026F")
    assert second.reused is True
    assert second.build_pk == first.build_pk


def test_processor_deduplicates_exact_resource_copies(tmp_path: Path):
    app_path, courses_path = _write_configs(tmp_path)
    app = load_app_config(app_path)
    courses = load_courses_config(courses_path)
    ensure_runtime_directories(app, courses)
    initialize_database(app.paths.db_path)
    repo = LectureVaultRepository(app.paths.db_path)
    course = repo.ensure_course(courses[0])

    for idx, rtype in enumerate(("LECTURE_SLIDE", "LAB_PRACTICE"), start=1):
        resource = repo.ensure_resource(
            course_pk=course.course_pk,
            resource_type=rtype,
            file_path_or_url=str(tmp_path / f"copy{idx}.pptx"),
            file_name=f"copy{idx}.pptx",
            mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
            sha256="d" * 64,
            parse_status="PARSED",
        )
        version = repo.create_resource_version(
            resource_pk=resource.resource_pk, sha256="d" * 64,
            preserved_path=None, file_size=100, parser_name="pptx",
            parser_version="stage5-v1", parse_status="PARSED",
            parsed_artifact_path=None, warning_count=0, indexed_at=None,
        )
        repo.replace_resource_blocks(
            version_pk=version.version_pk, resource_pk=resource.resource_pk,
            blocks=[{
                "block_id": "S0001", "ordinal": 0, "block_type": "PPTX_SLIDE",
                "locator": {"slide": 1},
                "text": "Autocorrelation Function (ACF) ACF autocorrelation function",
                "metadata": {},
            }],
        )

    result = CourseLexiconProcessor(app_config=app, repository=repo, courses=courses).build(
        course_code="TSDA", term="2026F"
    )
    terms = repo.list_course_lexicon_terms(course_pk=course.course_pk, build_pk=result.build_pk)
    acf = next(item for item in terms if item.canonical_term.lower() == "autocorrelation function")
    assert acf.resource_count == 1
