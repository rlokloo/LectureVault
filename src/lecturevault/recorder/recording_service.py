from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lecturevault.config import AppConfig
from lecturevault.db.models import Artifact, Job, Lecture, Marker, Recording
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.pipeline.states import JobState

from .audio_engine import AudioRecorder, RecordingConfig, RecordingResult, StreamFactory
from .markers import MarkerType


class RecordingServiceError(RuntimeError):
    """Raised when recording cannot proceed under the LectureVault contract."""


@dataclass(frozen=True)
class FinalizedRecording:
    lecture: Lecture
    job: Job
    recording: Recording
    artifact: Artifact
    result: RecordingResult


class RecordingService:
    def __init__(
        self,
        *,
        app_config: AppConfig,
        repository: LectureVaultRepository,
        stream_factory: StreamFactory | None = None,
    ) -> None:
        self.app_config = app_config
        self.repository = repository
        self.stream_factory = stream_factory
        self.lecture: Lecture | None = None
        self.job: Job | None = None
        self.recorder: AudioRecorder | None = None

    def start(
        self,
        *,
        lecture_id: str,
        recording_config: RecordingConfig,
        allow_retry: bool = False,
    ) -> None:
        if self.recorder is not None:
            raise RecordingServiceError("A recording session is already active in this service.")

        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise RecordingServiceError(f"Lecture not found: {lecture_id}")
        if self.repository.get_recording_for_lecture(lecture.lecture_pk) is not None:
            raise RecordingServiceError(
                f"Lecture {lecture_id} already has immutable master audio; overwrite is forbidden."
            )

        job = self.repository.get_pipeline_job_for_lecture(lecture.lecture_pk)
        if job is None:
            raise RecordingServiceError(f"Lecture {lecture_id} has no pipeline job.")

        if job.state == JobState.CREATED:
            job = self.repository.transition_job(job.job_pk, JobState.RECORDING, reason="recording_started")
        elif job.state == JobState.FAILED_RECORDING and allow_retry:
            job = self.repository.retry_job(
                job.job_pk,
                JobState.RECORDING,
                reason="explicit_recording_retry",
            )
        else:
            raise RecordingServiceError(
                f"Lecture {lecture_id} cannot start recording from job state {job.state}. "
                "Use --retry only for FAILED_RECORDING."
            )

        final_path = self.app_config.paths.data_dir / "audio" / "master" / f"{lecture_id}.wav"
        temp_dir = self.app_config.paths.data_dir / "audio" / "temp"
        recorder = AudioRecorder(
            final_path=final_path,
            temp_dir=temp_dir,
            config=recording_config,
            stream_factory=self.stream_factory,
        )

        try:
            recorder.start()
            self.repository.set_lecture_started(lecture.lecture_pk)
        except Exception as exc:
            self.repository.transition_job(
                job.job_pk,
                JobState.FAILED_RECORDING,
                reason="recording_start_failed",
                error_code="RECORDING_START_FAILED",
                error_message=str(exc),
            )
            raise

        self.lecture = lecture
        self.job = job
        self.recorder = recorder

    @property
    def position_sec(self) -> float:
        if self.recorder is None:
            return 0.0
        return self.recorder.position_sec

    @property
    def input_level(self) -> float:
        if self.recorder is None:
            return 0.0
        return self.recorder.input_level

    def pause(self) -> None:
        self._require_active().pause()

    def resume(self) -> None:
        self._require_active().resume()

    def add_marker(self, marker_type: MarkerType, *, note: str | None = None) -> Marker:
        recorder = self._require_active()
        if self.lecture is None:
            raise RecordingServiceError("No active lecture")
        return self.repository.create_marker(
            lecture_pk=self.lecture.lecture_pk,
            timestamp_sec=recorder.position_sec,
            marker_type=marker_type.value,
            note=note,
        )

    def stop(self) -> FinalizedRecording:
        recorder = self._require_active()
        if self.lecture is None or self.job is None:
            raise RecordingServiceError("Recording service lost lecture/job state")

        lecture = self.lecture
        job = self.job
        try:
            result = recorder.stop()
            recording, artifact = self.repository.register_finalized_recording(
                lecture_pk=lecture.lecture_pk,
                master_audio_path=result.file_path,
                format=result.format,
                duration_sec=result.duration_sec,
                sample_rate=result.sample_rate,
                channels=result.channels,
                file_size=result.file_size,
                sha256=result.sha256,
                quality_status="NOT_EVALUATED",
            )
            self.repository.set_lecture_ended(lecture.lecture_pk)
            job = self.repository.transition_job(
                job.job_pk,
                JobState.RECORDED,
                reason="recording_finalized",
            )
            updated_lecture = self.repository.get_lecture(lecture.lecture_id)
            assert updated_lecture is not None
            return FinalizedRecording(
                lecture=updated_lecture,
                job=job,
                recording=recording,
                artifact=artifact,
                result=result,
            )
        except Exception as exc:
            current = self.repository.get_job(job.job_pk)
            if current is not None and current.state == JobState.RECORDING:
                self.repository.transition_job(
                    job.job_pk,
                    JobState.FAILED_RECORDING,
                    reason="recording_finalize_failed",
                    error_code="RECORDING_FINALIZE_FAILED",
                    error_message=str(exc),
                )
            raise
        finally:
            self.recorder = None
            self.lecture = None
            self.job = None

    def abort(self, *, reason: str = "user_abort") -> Path | None:
        recorder = self._require_active()
        job = self.job
        partial = recorder.abort(reason=reason)
        if job is not None:
            current = self.repository.get_job(job.job_pk)
            if current is not None and current.state == JobState.RECORDING:
                self.repository.transition_job(
                    job.job_pk,
                    JobState.FAILED_RECORDING,
                    reason=reason,
                    error_code="RECORDING_ABORTED",
                    error_message=f"Partial audio: {partial}" if partial else None,
                )
        self.recorder = None
        self.lecture = None
        self.job = None
        return partial

    def _require_active(self) -> AudioRecorder:
        if self.recorder is None:
            raise RecordingServiceError("No active recording session")
        return self.recorder
