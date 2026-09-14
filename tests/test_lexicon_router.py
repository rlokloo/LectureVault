from datetime import date
from pathlib import Path

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.lexicon.router import LexiconRouter, resource_weeks


def _term(canonical, score, resource_name):
    return {
        "canonical_term": canonical,
        "normalized_term": canonical.lower(),
        "term_type": "PHRASE",
        "score": score,
        "occurrence_count": 3,
        "resource_count": 1,
        "visual_support_count": 0,
        "aliases": [],
        "evidence": [{
            "source_type": "RESOURCE_BLOCK", "matched_text": canonical, "weight": 3.0,
            "resource_name": resource_name, "locator": {"slide": 1},
        }],
    }


def test_resource_week_parser():
    assert resource_weeks("W1+2_Introduction.pptx") == {1, 2}
    assert resource_weeks("W4-5_Time Series.pptx") == {4, 5}
    assert resource_weeks("TimeSeries-Week02_Lab.pptx") == {2}


def test_router_boosts_current_week_and_transcript_match(tmp_path: Path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    cfg = CourseConfig(
        code="TSDA", slug="time_series_data_analysis", term="2026F",
        name_ko="시계열", name_en="Time Series", professor_id="N",
        lectures_per_week=2, default_duration_min=120, total_weeks=15,
    )
    course = repo.ensure_course(cfg)
    artifact = tmp_path / "lex.json"; artifact.write_text("{}")
    build = repo.upsert_course_lexicon_build(
        course_pk=course.course_pk, input_hash="b" * 64, extractor_version="stage6-v1",
        artifact_path=artifact, term_count=2, alias_count=0, evidence_count=2,
        visual_analysis_count=0,
    )
    repo.replace_course_lexicon_terms(
        build_pk=build.build_pk, course_pk=course.course_pk,
        terms=[
            _term("Autocorrelation Function", 6.0, "W1+2_Introduction.pptx"),
            _term("Time Series Regression", 7.0, "W4_D1-Time Series Regression.pptx"),
        ],
    )
    lecture, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=3,
        lecture_date=date(2026, 9, 10),
    )  # week 2
    router = LexiconRouter(repository=repo, course_configs=[cfg])
    selected = router.select(course_code="TSDA", term="2026F", lecture_id=lecture.lecture_id, limit=2)
    assert selected[0].canonical_term == "Autocorrelation Function"
    assert any(reason == "week=2" for reason in selected[0].reasons)
