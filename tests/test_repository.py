from datetime import date

import pytest

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.pipeline.states import JobState


def course_config() -> CourseConfig:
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
        current_week=2,
    )


def test_course_lecture_job_roundtrip(tmp_path):
    db_path = tmp_path / "lecturevault.sqlite3"
    initialize_database(db_path)
    repo = LectureVaultRepository(db_path)

    course = repo.ensure_course(course_config())
    assert course.course_code == "TSDA"

    lecture, job = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=4,
        lecture_date=date(2026, 9, 9),
    )
    assert lecture.lecture_id == "TSDA-2026F-20260909-L04"
    assert job is not None
    assert job.state == JobState.CREATED

    job = repo.transition_job(job.job_pk, JobState.RECORDING, reason="test")
    assert job.state == JobState.RECORDING

    job = repo.transition_job(job.job_pk, JobState.FAILED_RECORDING, reason="simulated")
    assert job.state == JobState.FAILED_RECORDING

    job = repo.retry_job(job.job_pk, JobState.RECORDING, reason="retry after simulated failure")
    assert job.state == JobState.RECORDING
    assert job.attempt_count == 1

    events = repo.list_job_events(job.job_pk)
    assert [e["to_state"] for e in events] == [
        "CREATED",
        "RECORDING",
        "FAILED_RECORDING",
        "RECORDING",
    ]


def test_duplicate_lecture_sequence_rejected(tmp_path):
    db_path = tmp_path / "lecturevault.sqlite3"
    initialize_database(db_path)
    repo = LectureVaultRepository(db_path)
    repo.ensure_course(course_config())

    repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=1,
        lecture_date=date(2026, 9, 9),
    )

    with pytest.raises(Exception):
        repo.create_lecture(
            course_code="TSDA",
            term="2026F",
            lecture_sequence=1,
            lecture_date=date(2026, 9, 10),
        )
