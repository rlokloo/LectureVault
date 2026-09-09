from datetime import date

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database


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
        current_week=2,
    )


def test_recording_and_markers_persist(tmp_path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    repo.ensure_course(_course())
    lecture, _ = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=4,
        lecture_date=date(2026, 9, 9),
    )

    audio = tmp_path / "lecture.wav"
    audio.write_bytes(b"RIFFtest")
    recording, artifact = repo.register_finalized_recording(
        lecture_pk=lecture.lecture_pk,
        master_audio_path=audio,
        format="WAV",
        duration_sec=10.5,
        sample_rate=48000,
        channels=1,
        file_size=audio.stat().st_size,
        sha256="a" * 64,
        quality_status="NOT_EVALUATED",
    )
    assert recording.duration_sec == 10.5
    assert artifact.artifact_type == "MASTER_AUDIO"

    marker = repo.create_marker(
        lecture_pk=lecture.lecture_pk,
        timestamp_sec=3.25,
        marker_type="UNCLEAR",
    )
    assert marker.marker_type == "UNCLEAR"
    assert repo.list_markers(lecture.lecture_pk)[0].timestamp_sec == 3.25
