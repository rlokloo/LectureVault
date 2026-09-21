from __future__ import annotations

from dataclasses import dataclass

from lecturevault.db.models import PipelineRun, PipelineStepRun
from lecturevault.transcript.review import ReviewCandidate


@dataclass(frozen=True)
class LectureListItem:
    lecture_id: str
    lecture_pk: str
    course_code: str
    term: str
    lecture_date: str
    lecture_sequence: int
    status: str
    has_recording: bool




@dataclass(frozen=True)
class LectureAudioSource:
    audio_path: str
    duration_sec: float


@dataclass(frozen=True)
class PipelineSnapshot:
    run: PipelineRun
    steps: tuple[PipelineStepRun, ...]

    @property
    def provider_call_count(self) -> int:
        return sum(int(item.provider_call_count) for item in self.steps)


@dataclass(frozen=True)
class AmbiguityReviewItem:
    ambiguity_pk: str
    segment_pk: str
    segment_id: str
    start_sec: float
    end_sec: float
    raw_text: str
    segment_text: str
    ambiguity_type: str
    ambiguity_family: str
    detection_score: float | None
    current_resolution_status: str | None
    current_resolved_text: str | None
    candidates: tuple[ReviewCandidate, ...]
    audio_path: str | None


@dataclass(frozen=True)
class PipelineActionResult:
    pipeline_run_pk: str
    status: str
    provider_call_count: int
