from datetime import date

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database


def test_next_lecture_sequence_tracks_existing_lectures(tmp_path):
    db = tmp_path / "lecturevault.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    repo.ensure_course(
        CourseConfig(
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
    )

    assert repo.next_lecture_sequence("TSDA", "2026F") == 1
    repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=4,
        lecture_date=date(2026, 9, 9),
    )
    assert repo.next_lecture_sequence("TSDA", "2026F") == 5
