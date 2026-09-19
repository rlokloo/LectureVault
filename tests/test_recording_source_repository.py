from datetime import date

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database


def _course():
    return CourseConfig(
        code="TSDA",
        slug="time_series_data_analysis",
        term="2026F",
        name_ko="시계열데이터분석및실습",
        name_en="Time Series Data Analysis and Practice",
        professor_id="Professor N",
        lectures_per_week=2,
        default_duration_min=120,
        total_weeks=15,
    )


def test_recording_source_table_is_added_without_breaking_existing_schema(tmp_path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    assert SCHEMA_VERSION == 13
    repo = LectureVaultRepository(db)
    repo.ensure_course(_course())
    lecture, _ = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=1,
        lecture_date=date(2026, 9, 3),
    )
    assert repo.get_recording_source_for_lecture(lecture.lecture_pk) is None
