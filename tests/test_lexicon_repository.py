from pathlib import Path

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database


def test_schema_v5_and_lexicon_repository(tmp_path: Path):
    assert SCHEMA_VERSION == 18
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    course = repo.ensure_course(CourseConfig(
        code="TSDA", slug="time_series_data_analysis", term="2026F",
        name_ko="시계열", name_en="Time Series", professor_id="N",
        lectures_per_week=2, default_duration_min=120, total_weeks=15,
    ))
    artifact = tmp_path / "lexicon.json"
    artifact.write_text("{}", encoding="utf-8")
    build = repo.upsert_course_lexicon_build(
        course_pk=course.course_pk, input_hash="a" * 64, extractor_version="stage6-v1",
        artifact_path=artifact, term_count=1, alias_count=1, evidence_count=1,
        visual_analysis_count=0,
    )
    rows = repo.replace_course_lexicon_terms(
        build_pk=build.build_pk,
        course_pk=course.course_pk,
        terms=[{
            "canonical_term": "Autocorrelation Function",
            "normalized_term": "autocorrelation function",
            "term_type": "PHRASE",
            "score": 9.5,
            "occurrence_count": 4,
            "resource_count": 2,
            "visual_support_count": 0,
            "aliases": [{"alias": "ACF", "normalized_alias": "acf"}],
            "evidence": [{
                "source_type": "RESOURCE_BLOCK", "matched_text": "Autocorrelation Function",
                "weight": 3.0, "locator": {"slide": 1},
            }],
        }],
    )
    assert rows[0].canonical_term == "Autocorrelation Function"
    assert repo.get_latest_course_lexicon_build(course.course_pk).build_pk == build.build_pk
    assert repo.list_course_lexicon_aliases(rows[0].term_pk)[0].alias == "ACF"
    assert repo.list_course_lexicon_evidence(rows[0].term_pk)[0].matched_text == "Autocorrelation Function"
