from __future__ import annotations

from datetime import date
import threading
import time

from lecturevault.config import AppConfig, AppPaths, CourseConfig, LoggingConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.pipeline.states import JobState
from lecturevault.recorder.audio_engine import RecordingConfig
from lecturevault.recorder.markers import MarkerType
from lecturevault.recorder.recording_service import RecordingService


class FakeStream:
    def __init__(self, config, callback):
        self.config = config
        self.callback = callback
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        def run():
            data = b"\x00\x00" * self.config.blocksize
            while not self.stop_event.is_set():
                self.callback(data, self.config.blocksize, None, None)
                time.sleep(0.002)
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=1)

    def close(self):
        pass


class Factory:
    def open(self, *, config, callback):
        return FakeStream(config, callback)


def test_service_moves_job_created_to_recorded_and_persists_marker(tmp_path):
    paths = AppPaths(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        courses_dir=tmp_path / "courses",
        logs_dir=tmp_path / "logs",
        db_path=tmp_path / "data" / "lecturevault.sqlite3",
    )
    config = AppConfig(
        name="LectureVault",
        environment="test",
        paths=paths,
        logging=LoggingConfig(),
    )
    initialize_database(paths.db_path)
    repo = LectureVaultRepository(paths.db_path)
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
            current_week=2,
        )
    )
    lecture, job = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=4,
        lecture_date=date(2026, 9, 9),
    )
    assert job is not None

    service = RecordingService(
        app_config=config,
        repository=repo,
        stream_factory=Factory(),
    )
    service.start(
        lecture_id=lecture.lecture_id,
        recording_config=RecordingConfig(sample_rate=8000, blocksize=80),
    )
    time.sleep(0.02)
    marker = service.add_marker(MarkerType.IMPORTANT)
    assert marker.timestamp_sec > 0
    finalized = service.stop()

    assert finalized.job.state == JobState.RECORDED
    assert finalized.result.file_path.exists()
    assert repo.get_recording_for_lecture(lecture.lecture_pk) is not None
    assert len(repo.list_markers(lecture.lecture_pk)) == 1
