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
    raw_start_char: int
    raw_end_char: int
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


@dataclass(frozen=True)
class VerificationAudioSpan:
    evidence_pk: str
    segment_id: str | None
    start_sec: float
    end_sec: float
    excerpt: str
    audio_path: str | None


@dataclass(frozen=True)
class VerificationEvidenceItem:
    evidence_pk: str
    evidence_role: str
    source_type: str
    title: str
    text: str
    locator: str | None
    audio_spans: tuple[VerificationAudioSpan, ...]


@dataclass(frozen=True)
class SupportingClaimChoice:
    claim_pk: str
    claim_id: str
    claim_text: str


@dataclass(frozen=True)
class VerificationReviewItem:
    result_pk: str
    resolution_pk: str | None
    section_pk: str | None
    section_name_en: str
    section_name_ko: str
    target_type: str
    target_pk: str
    dimension: str
    verdict: str
    severity: str
    verification_basis: str
    rationale: str
    action: str | None
    approval_state: str | None
    requires_human: bool
    resolution_rationale: str | None
    allowed_actions: tuple[str, ...]
    editable: bool
    evidence: tuple[VerificationEvidenceItem, ...]
    supporting_claim_choices: tuple[SupportingClaimChoice, ...]
    replacement_text: str | None
    replacement_text_ko: str | None
    replacement_supporting_claim_pks: tuple[str, ...]
    omit_flag: bool


@dataclass(frozen=True)
class VerificationReviewSnapshot:
    source_verification_run_pk: str | None
    resolution_run_pk: str | None
    resolution_status: str | None
    final_status: str | None
    targeted_verification_run_pk: str | None
    source_note_run_pk: str | None
    items: tuple[VerificationReviewItem, ...]

    @property
    def read_only(self) -> bool:
        return self.resolution_status in {"READY_FOR_REVERIFY", "COMPLETED"}

@dataclass(frozen=True)
class PublicationPreviewSnapshot:
    lecture_id: str
    publishable: bool
    error_message: str | None
    publication_status: str | None
    held_section_count: int
    warning_count: int
    preview_mode: str
    graph_run_pk: str | None
    would_reuse: bool
    reuse_reason: str
    candidate_version: int | None
    candidate_path: str | None
    active_version: int | None
    active_published_note_pk: str | None
    active_path: str | None
    active_contract_version: str | None
    historical_highest_version: int | None
    historical_highest_published_note_pk: str | None
    historical_highest_path: str | None
    historical_highest_contract_version: str | None
    anchor_status: str | None
    anchor_target_published_note_pk: str | None
    anchor_target_version: int | None
    active_concept_count: int
    active_relation_count: int
    held_section_names: tuple[str, ...]
    projection_conflicts: tuple[str, ...]
    markdown: str
