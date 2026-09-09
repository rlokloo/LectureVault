from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.identity import make_lecture_id
from lecturevault.pipeline.states import JobState

from .audio_engine import RecordingConfig
from .device_manager import DeviceManager, DeviceProbeResult, InputDevice
from .markers import MarkerType
from .recording_service import FinalizedRecording, RecordingService


class RecorderControllerError(RuntimeError):
    """Raised when GUI/controller actions violate the recorder contract."""


@dataclass(frozen=True)
class ActiveRecordingSession:
    lecture_id: str
    device: InputDevice
    sample_rate: int


ServiceFactory = Callable[[], RecordingService]


class RecorderController:
    """UI-independent orchestration for the Stage 2 recorder.

    The controller owns the currently active ``RecordingService`` and exposes a
    small synchronous API that can be driven by PySide6, tests, or a future UI.
    """

    def __init__(
        self,
        *,
        app_config: AppConfig,
        courses: list[CourseConfig],
        repository: LectureVaultRepository,
        device_manager: DeviceManager | None = None,
        service_factory: ServiceFactory | None = None,
    ) -> None:
        self.app_config = app_config
        self.courses = courses
        self.repository = repository
        self.device_manager = device_manager or DeviceManager()
        self._service_factory = service_factory or (
            lambda: RecordingService(app_config=app_config, repository=repository)
        )
        self._service: RecordingService | None = None
        self._active: ActiveRecordingSession | None = None

    @property
    def active_session(self) -> ActiveRecordingSession | None:
        return self._active

    @property
    def is_active(self) -> bool:
        return self._service is not None

    @property
    def position_sec(self) -> float:
        return self._service.position_sec if self._service else 0.0

    @property
    def input_level(self) -> float:
        return self._service.input_level if self._service else 0.0

    def course(self, course_code: str, term: str) -> CourseConfig:
        for course in self.courses:
            if course.code == course_code.upper() and course.term == term.upper():
                return course
        raise RecorderControllerError(f"Configured course not found: {course_code}/{term}")

    def next_sequence(self, course_code: str, term: str) -> int:
        return self.repository.next_lecture_sequence(course_code, term)

    def probe_devices(self, *, sample_rate: int = 48_000) -> list[DeviceProbeResult]:
        return self.device_manager.list_probed_input_devices(
            requested_sample_rate=sample_rate,
            channels=1,
            dtype="int16",
        )

    def usable_devices(self, *, sample_rate: int = 48_000) -> list[DeviceProbeResult]:
        return [probe for probe in self.probe_devices(sample_rate=sample_rate) if probe.usable]

    def start(
        self,
        *,
        course_code: str,
        term: str,
        lecture_sequence: int,
        lecture_date: date,
        device_selector: int | str | None = "default",
        requested_sample_rate: int = 48_000,
        blocksize: int = 2_048,
    ) -> ActiveRecordingSession:
        if self._service is not None:
            raise RecorderControllerError("A recording session is already active.")
        if lecture_sequence <= 0:
            raise RecorderControllerError("Lecture sequence must be positive.")

        course = self.course(course_code, term)
        lecture_id = make_lecture_id(
            course_code=course.code,
            term=course.term,
            lecture_date=lecture_date,
            sequence=lecture_sequence,
        )
        lecture = self.repository.get_lecture(lecture_id)
        allow_retry = False
        if lecture is None:
            lecture, _ = self.repository.create_lecture(
                course_code=course.code,
                term=course.term,
                lecture_sequence=lecture_sequence,
                lecture_date=lecture_date,
            )
        else:
            recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
            job = self.repository.get_pipeline_job_for_lecture(lecture.lecture_pk)
            if recording is not None:
                raise RecorderControllerError(
                    f"Lecture {lecture_id} already has immutable master audio. "
                    "Choose a new lecture sequence."
                )
            if job is None:
                raise RecorderControllerError(
                    f"Existing lecture {lecture_id} has no pipeline job."
                )
            if job.state == JobState.FAILED_RECORDING:
                # Clicking Start again on the same GUI lecture is an explicit retry.
                allow_retry = True
            elif job.state != JobState.CREATED:
                raise RecorderControllerError(
                    f"Existing lecture {lecture_id} is not recordable from state {job.state}."
                )

        device, settings = self.device_manager.resolve_recording_settings(
            selector=device_selector,
            requested_sample_rate=requested_sample_rate,
            channels=1,
            dtype="int16",
        )

        service = self._service_factory()
        service.start(
            lecture_id=lecture_id,
            recording_config=RecordingConfig(
                sample_rate=settings.sample_rate,
                channels=1,
                dtype="int16",
                sample_width_bytes=2,
                blocksize=blocksize,
                device_id=settings.device_id,
            ),
            allow_retry=allow_retry,
        )

        self._service = service
        self._active = ActiveRecordingSession(
            lecture_id=lecture_id,
            device=device,
            sample_rate=settings.sample_rate,
        )
        return self._active

    def pause(self) -> None:
        self._require_service().pause()

    def resume(self) -> None:
        self._require_service().resume()

    def add_marker(self, marker_type: MarkerType, *, note: str | None = None):
        return self._require_service().add_marker(marker_type, note=note)

    def stop(self) -> FinalizedRecording:
        service = self._require_service()
        try:
            return service.stop()
        finally:
            self._service = None
            self._active = None

    def abort(self, *, reason: str = "gui_abort"):
        service = self._require_service()
        try:
            return service.abort(reason=reason)
        finally:
            self._service = None
            self._active = None

    def _require_service(self) -> RecordingService:
        if self._service is None:
            raise RecorderControllerError("No active recording session.")
        return self._service
