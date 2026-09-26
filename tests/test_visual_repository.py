from __future__ import annotations

from pathlib import Path

from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database, SCHEMA_VERSION
from lecturevault.config import CourseConfig


def test_schema_v4_visual_tables_and_repository(tmp_path: Path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    assert SCHEMA_VERSION == 19
    repo = LectureVaultRepository(db)
    course = repo.ensure_course(CourseConfig(
        code="TSDA", slug="time_series_data_analysis", term="2026F",
        name_ko="시계열", name_en="Time Series", professor_id="N",
        lectures_per_week=2, default_duration_min=120, total_weeks=15,
    ))
    resource = repo.ensure_resource(
        course_pk=course.course_pk, resource_type="LECTURE_SLIDE",
        file_path_or_url=str(tmp_path / "slides.pdf"), file_name="slides.pdf",
        mime_type="application/pdf", sha256="a" * 64, parse_status="PARSED",
    )
    version = repo.create_resource_version(
        resource_pk=resource.resource_pk, sha256="a" * 64,
        preserved_path=None, file_size=1, parser_name="pdf", parser_version="1",
        parse_status="PARSED", parsed_artifact_path=None, warning_count=0,
        indexed_at=None,
    )
    img = tmp_path / "p.png"
    img.write_bytes(b"png")
    visuals = repo.replace_resource_visuals(
        version_pk=version.version_pk,
        resource_pk=resource.resource_pk,
        visuals=[{
            "visual_id": "P0001", "ordinal": 0, "locator": {"page": 1},
            "image_path": img, "image_sha256": "b" * 64,
            "width_px": 100, "height_px": 50, "importance": "VISUAL_RELEVANT",
            "features": {"picture_count": 1}, "renderer": "test", "render_status": "RENDERED",
        }],
    )
    assert len(visuals) == 1
    assert repo.list_resource_visuals(resource_pk=resource.resource_pk)[0].visual_id == "P0001"
    analysis = repo.create_resource_visual_analysis(
        visual_pk=visuals[0].visual_pk, provider="openai", model="gpt-5.6-terra",
        prompt_version="v1", input_hash="c" * 64, output_json='{"summary":"ok"}', output_path=tmp_path / 'analysis.json',
        input_tokens=100, output_tokens=20, estimated_cost=0.00044,
    )
    assert repo.get_resource_visual_analysis(
        visual_pk=visuals[0].visual_pk, provider="openai", model="gpt-5.6-terra",
        prompt_version="v1", input_hash="c" * 64,
    ).analysis_pk == analysis.analysis_pk
