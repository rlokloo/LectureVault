from __future__ import annotations

from pathlib import Path

from lecturevault.config import AppConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.pipeline.factory import create_default_pipeline_executor
from lecturevault.pipeline.orchestrator import PipelineOrchestrator
from lecturevault.review_console.models import (
    AmbiguityReviewItem,
    LectureAudioSource,
    LectureListItem,
    PipelineActionResult,
    PipelineSnapshot,
)
from lecturevault.transcript.review import TranscriptReviewService


class ReviewConsoleService:
    """Read/action façade for the Stage 12.2 Review Console.

    Merely loading the console is side-effect free. Mutations are restricted to
    explicit review decisions and explicit pipeline start/resume actions.
    """

    def __init__(
        self,
        *,
        app_config: AppConfig,
        course_configs: tuple[CourseConfig, ...],
        repository: LectureVaultRepository,
        vault_path: Path | None = None,
        lecture_notes_dir: str | None = None,
        concepts_dir: str | None = None,
    ) -> None:
        self.app_config = app_config
        self.course_configs = course_configs
        self.repository = repository
        self.vault_path = vault_path if vault_path is not None else app_config.obsidian.vault_path
        self.lecture_notes_dir = lecture_notes_dir or app_config.obsidian.lecture_notes_dir
        self.concepts_dir = concepts_dir or f"{self.lecture_notes_dir}/Concepts"

    def list_lectures(self) -> tuple[LectureListItem, ...]:
        result: list[LectureListItem] = []
        for lecture in self.repository.list_lectures(newest_first=True):
            course = self.repository.get_course_by_pk(lecture.course_pk)
            recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
            result.append(
                LectureListItem(
                    lecture_id=lecture.lecture_id,
                    lecture_pk=lecture.lecture_pk,
                    course_code=course.course_code if course else "?",
                    term=course.term if course else "?",
                    lecture_date=lecture.lecture_date.isoformat(),
                    lecture_sequence=int(lecture.lecture_sequence),
                    status=getattr(lecture.status, "value", str(lecture.status)),
                    has_recording=recording is not None,
                )
            )
        return tuple(result)


    def lecture_audio_source(self, lecture_id: str) -> LectureAudioSource | None:
        lecture = self._lecture(lecture_id)
        recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
        if recording is None or not recording.master_audio_path:
            return None
        return LectureAudioSource(
            audio_path=str(recording.master_audio_path),
            duration_sec=float(recording.duration_sec),
        )

    def pipeline_runs(self, lecture_id: str) -> tuple[PipelineSnapshot, ...]:
        lecture = self._lecture(lecture_id)
        runs = self.repository.list_pipeline_runs(lecture_pk=lecture.lecture_pk)
        return tuple(
            PipelineSnapshot(
                run=run,
                steps=tuple(self.repository.list_pipeline_step_runs(run.pipeline_run_pk)),
            )
            for run in reversed(runs)
        )

    def pipeline_snapshot(self, lecture_id: str, pipeline_run_pk: str | None = None) -> PipelineSnapshot | None:
        snapshots = self.pipeline_runs(lecture_id)
        if pipeline_run_pk is None:
            return snapshots[0] if snapshots else None
        for item in snapshots:
            if item.run.pipeline_run_pk == pipeline_run_pk:
                return item
        raise KeyError(f"Pipeline run not found for lecture {lecture_id}: {pipeline_run_pk}")

    def ambiguity_queue(self, lecture_id: str) -> tuple[AmbiguityReviewItem, ...]:
        lecture = self._lecture(lecture_id)
        recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
        audio_path = recording.master_audio_path if recording is not None else None
        segments = {
            item.segment_pk: item
            for item in self.repository.list_transcript_segments(
                lecture_pk=lecture.lecture_pk,
                transcript_level="RAW",
            )
        }
        service = self._transcript_review_service()
        result: list[AmbiguityReviewItem] = []
        for item in service.list_queue(lecture_id=lecture_id):
            segment = segments.get(item.segment_pk)
            if segment is None:
                continue
            result.append(
                AmbiguityReviewItem(
                    ambiguity_pk=item.ambiguity_pk,
                    segment_pk=item.segment_pk,
                    segment_id=item.segment_id,
                    start_sec=float(segment.start_sec),
                    end_sec=float(segment.end_sec),
                    raw_text=item.raw_text,
                    segment_text=segment.text,
                    ambiguity_type=item.ambiguity_type,
                    ambiguity_family=item.ambiguity_family,
                    detection_score=item.detection_score,
                    current_resolution_status=item.current_resolution_status,
                    current_resolved_text=item.current_resolved_text,
                    candidates=item.candidates,
                    audio_path=audio_path,
                )
            )
        return tuple(result)

    def accept_ambiguity_candidate(self, *, ambiguity_pk: str, candidate_pk: str, reason: str | None = None):
        return self._transcript_review_service().accept(
            ambiguity_pk=ambiguity_pk,
            candidate_pk=candidate_pk,
            reason=reason,
        )

    def accept_ambiguity_text(self, *, ambiguity_pk: str, resolved_text: str, reason: str | None = None):
        return self._transcript_review_service().accept(
            ambiguity_pk=ambiguity_pk,
            resolved_text=resolved_text,
            reason=reason,
        )

    def reject_ambiguity(self, *, ambiguity_pk: str, reason: str | None = None):
        return self._transcript_review_service().reject(ambiguity_pk=ambiguity_pk, reason=reason)

    def start_pipeline(self, lecture_id: str) -> PipelineActionResult:
        if self.vault_path is None:
            raise ValueError("Obsidian vault path is not configured for Review Console pipeline execution")
        executor = self._executor(lecture_id=lecture_id, no_publish=False)
        report = PipelineOrchestrator(repository=self.repository, executor=executor).start(
            lecture_id=lecture_id,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
            mode="STANDARD",
        )
        return PipelineActionResult(
            pipeline_run_pk=report.run.pipeline_run_pk,
            status=report.run.status,
            provider_call_count=sum(int(step.provider_call_count) for step in report.steps),
        )

    def resume_pipeline(self, lecture_id: str, pipeline_run_pk: str) -> PipelineActionResult:
        lecture = self._lecture(lecture_id)
        run = self.repository.get_pipeline_run(pipeline_run_pk)
        if run is None or run.lecture_pk != lecture.lecture_pk:
            raise KeyError(f"Pipeline run not found for lecture {lecture_id}: {pipeline_run_pk}")
        executor = create_default_pipeline_executor(
            app_config=self.app_config,
            course_configs=self.course_configs,
            repository=self.repository,
            lecture_id=lecture_id,
            vault_path=Path(run.vault_path) if run.vault_path else None,
            lecture_notes_dir=run.lecture_notes_dir,
            concepts_dir=run.concepts_dir,
            no_publish=run.mode == "NO_PUBLISH",
        )
        report = PipelineOrchestrator(repository=self.repository, executor=executor).resume(
            pipeline_run_pk=run.pipeline_run_pk
        )
        return PipelineActionResult(
            pipeline_run_pk=report.run.pipeline_run_pk,
            status=report.run.status,
            provider_call_count=sum(int(step.provider_call_count) for step in report.steps),
        )

    def _executor(self, *, lecture_id: str, no_publish: bool):
        return create_default_pipeline_executor(
            app_config=self.app_config,
            course_configs=self.course_configs,
            repository=self.repository,
            lecture_id=lecture_id,
            vault_path=self.vault_path,
            lecture_notes_dir=self.lecture_notes_dir,
            concepts_dir=self.concepts_dir,
            no_publish=no_publish,
        )

    def _lecture(self, lecture_id: str):
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        return lecture

    def _transcript_review_service(self) -> TranscriptReviewService:
        return TranscriptReviewService(
            repository=self.repository,
            detector_version=self.app_config.ambiguity_detection.detector_version,
        )
