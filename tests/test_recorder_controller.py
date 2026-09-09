from __future__ import annotations

from datetime import date
from pathlib import Path

from lecturevault.config import AppConfig, AppPaths, CourseConfig, LoggingConfig
from lecturevault.db.models import Artifact, Job, Lecture, Marker, Recording
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.pipeline.states import JobState, JobType
from lecturevault.recorder.controller import RecorderController
from lecturevault.recorder.device_manager import (
    DeviceProbeResult,
    InputDevice,
    RecordingDeviceSettings,
)
from lecturevault.recorder.markers import MarkerType
from lecturevault.recorder.recording_service import FinalizedRecording
from lecturevault.recorder.audio_engine import RecordingResult


class FakeManager:
    device = InputDevice(
        device_id=9,
        name="Microphone Array",
        hostapi="Windows WASAPI",
        max_input_channels=2,
        default_sample_rate=48000.0,
    )

    def list_probed_input_devices(self, **kwargs):
        return [
            DeviceProbeResult(
                device=self.device,
                usable=True,
                sample_rate=48000,
                recommended=True,
            )
        ]

    def resolve_recording_settings(self, **kwargs):
        return self.device, RecordingDeviceSettings(
            device_id=9,
            sample_rate=48000,
            channels=1,
        )


class FakeService:
    def __init__(self, repo):
        self.repo = repo
        self.position_sec = 12.5
        self.input_level = 0.42
        self.started = None
        self.paused = False

    def start(self, *, lecture_id, recording_config, allow_retry=False):
        self.started = lecture_id
        lecture = self.repo.get_lecture(lecture_id)
        job = self.repo.get_pipeline_job_for_lecture(lecture.lecture_pk)
        self.repo.transition_job(job.job_pk, JobState.RECORDING, reason="fake_start")

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def add_marker(self, marker_type, *, note=None):
        lecture = self.repo.get_lecture(self.started)
        return self.repo.create_marker(
            lecture_pk=lecture.lecture_pk,
            timestamp_sec=self.position_sec,
            marker_type=marker_type.value,
            note=note,
        )

    def stop(self):
        lecture = self.repo.get_lecture(self.started)
        job = self.repo.get_pipeline_job_for_lecture(lecture.lecture_pk)
        self.repo.transition_job(job.job_pk, JobState.RECORDED, reason="fake_stop")
        result = RecordingResult(
            file_path=Path("fake.wav"),
            duration_sec=12.5,
            sample_rate=48000,
            channels=1,
            sample_width_bytes=2,
            file_size=10,
            sha256="abc",
        )
        return FinalizedRecording(
            lecture=self.repo.get_lecture(self.started),
            job=self.repo.get_pipeline_job_for_lecture(lecture.lecture_pk),
            recording=Recording(
                recording_pk="recording_fake",
                lecture_pk=lecture.lecture_pk,
                master_audio_path="fake.wav",
                format="WAV",
                duration_sec=12.5,
                sample_rate=48000,
                channels=1,
                file_size=10,
                sha256="abc",
                quality_status="NOT_EVALUATED",
                created_at="now",
            ),
            artifact=Artifact(
                artifact_pk="artifact_fake",
                lecture_pk=lecture.lecture_pk,
                artifact_type="MASTER_AUDIO",
                file_path="fake.wav",
                schema_version="1.0",
                sha256="abc",
                producer="test",
                producer_version="test",
                created_at="now",
            ),
            result=result,
        )

    def abort(self, *, reason):
        return None


def test_controller_creates_lecture_and_controls_recording(tmp_path):
    paths = AppPaths(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        courses_dir=tmp_path / "courses",
        logs_dir=tmp_path / "logs",
        db_path=tmp_path / "data" / "lecturevault.sqlite3",
    )
    app_config = AppConfig(
        name="LectureVault",
        environment="test",
        paths=paths,
        logging=LoggingConfig(),
    )
    course = CourseConfig(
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
    initialize_database(paths.db_path)
    repo = LectureVaultRepository(paths.db_path)
    repo.ensure_course(course)

    controller = RecorderController(
        app_config=app_config,
        courses=[course],
        repository=repo,
        device_manager=FakeManager(),
        service_factory=lambda: FakeService(repo),
    )

    session = controller.start(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=1,
        lecture_date=date(2026, 9, 9),
        device_selector=9,
    )
    assert session.lecture_id == "TSDA-2026F-20260909-L01"
    assert controller.is_active
    assert controller.position_sec == 12.5
    assert controller.input_level == 0.42

    marker = controller.add_marker(MarkerType.UNCLEAR)
    assert marker.marker_type == "UNCLEAR"
    controller.pause()
    controller.resume()
    finalized = controller.stop()
    assert finalized.job.state == JobState.RECORDED
    assert not controller.is_active
