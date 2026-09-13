from datetime import date

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database


def test_stage3_recording_quality_and_latest_artifact(tmp_path):
    db = tmp_path / "lv.sqlite3"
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
    lecture, _ = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=1,
        lecture_date=date(2026, 9, 9),
    )
    path = tmp_path / "fake.wav"
    path.write_bytes(b"RIFF")
    repo.register_finalized_recording(
        lecture_pk=lecture.lecture_pk,
        master_audio_path=path,
        format="WAV",
        duration_sec=1.0,
        sample_rate=48000,
        channels=1,
        file_size=4,
        sha256="a" * 64,
        quality_status="NOT_EVALUATED",
    )
    updated = repo.update_recording_quality_status(
        lecture_pk=lecture.lecture_pk,
        quality_status="PASS",
    )
    assert updated.quality_status == "PASS"
    artifact = repo.create_artifact(
        lecture_pk=lecture.lecture_pk,
        artifact_type="AUDIO_PROCESSING_MANIFEST",
        file_path=tmp_path / "manifest.json",
    )
    latest = repo.get_latest_artifact(
        lecture_pk=lecture.lecture_pk,
        artifact_type="AUDIO_PROCESSING_MANIFEST",
    )
    assert latest.artifact_pk == artifact.artifact_pk
