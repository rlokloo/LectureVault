from __future__ import annotations

from dataclasses import asdict, dataclass
from lecturevault.db.models import (
    AmbiguityCandidate,
    AmbiguityResolution,
    TranscriptAmbiguity,
    TranscriptSegment,
)
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.transcript.overlay import ResolutionOverlay, apply_resolution_overlays
from lecturevault.transcript.snapshots import (
    raw_transcript_snapshot_hash,
    resolution_snapshot_hash,
)


HUMAN_REVIEW_VERSION = "stage74-human-review-v1"
RESOLVED_VIEW_VERSION = "stage74-resolved-view-v1"
_CURRENT_APPLIED = frozenset({"AUTO_RESOLVED", "MANUALLY_ACCEPTED"})
_CURRENT_PENDING = frozenset({"REVIEW_REQUIRED", "UNRESOLVED"})
_CURRENT_MANUAL = frozenset({"MANUALLY_ACCEPTED", "MANUALLY_REJECTED"})


@dataclass(frozen=True)
class ReviewCandidate:
    candidate_pk: str
    candidate_text: str
    candidate_source: str
    rank: int
    eligible_for_auto_resolution: bool


@dataclass(frozen=True)
class ReviewQueueItem:
    ambiguity_pk: str
    segment_pk: str
    segment_id: str
    raw_start_char: int
    raw_end_char: int
    raw_text: str
    ambiguity_type: str
    ambiguity_family: str
    detection_score: float | None
    ambiguity_status: str
    current_resolution_pk: str | None
    current_resolution_status: str | None
    current_resolved_text: str | None
    candidates: tuple[ReviewCandidate, ...]

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["candidates"] = [asdict(item) for item in self.candidates]
        return payload


@dataclass(frozen=True)
class ManualReviewResult:
    resolution: AmbiguityResolution
    reused: bool


@dataclass(frozen=True)
class ResolvedTranscriptSegment:
    segment_pk: str
    segment_id: str
    start_sec: float
    end_sec: float
    language: str | None
    raw_text: str
    resolved_text: str
    applied_resolution_pks: tuple[str, ...]
    pending_ambiguity_pks: tuple[str, ...]
    raw_preserving_ambiguity_pks: tuple[str, ...]

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ResolvedTranscriptView:
    lecture_id: str
    lecture_pk: str
    detector_version: str
    view_version: str
    raw_snapshot_hash: str
    resolution_snapshot_hash: str
    segment_count: int
    ambiguity_count: int
    applied_resolution_count: int
    pending_ambiguity_count: int
    raw_preserving_ambiguity_count: int
    segments: tuple[ResolvedTranscriptSegment, ...]
    text: str

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["segments"] = [item.to_dict() for item in self.segments]
        return payload


class TranscriptReviewService:
    """Stage 7.4 manual review lifecycle and immutable resolved transcript view.

    Human review appends a new resolution decision; it never edits or deletes a
    previous resolution and never mutates the immutable RAW transcript.
    """

    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        detector_version: str,
        review_version: str = HUMAN_REVIEW_VERSION,
        view_version: str = RESOLVED_VIEW_VERSION,
    ):
        self.repository = repository
        self.detector_version = detector_version.strip()
        self.review_version = review_version.strip()
        self.view_version = view_version.strip()
        if not self.detector_version:
            raise ValueError("detector_version is required")
        if not self.review_version:
            raise ValueError("review_version is required")
        if not self.view_version:
            raise ValueError("view_version is required")

    def _require_current_ambiguity(self, ambiguity_pk: str) -> TranscriptAmbiguity:
        ambiguity = self.repository.get_transcript_ambiguity(ambiguity_pk)
        if ambiguity is None:
            raise KeyError(f"Ambiguity not found: {ambiguity_pk}")
        if ambiguity.detector_version != self.detector_version:
            raise ValueError(
                "Manual review is restricted to the current ambiguity detector version: "
                f"expected={self.detector_version}, actual={ambiguity.detector_version}"
            )
        return ambiguity

    def _candidate(self, ambiguity_pk: str, candidate_pk: str) -> AmbiguityCandidate:
        for candidate in self.repository.list_ambiguity_candidates(ambiguity_pk):
            if candidate.candidate_pk == candidate_pk:
                return candidate
        raise KeyError(f"Ambiguity candidate not found for {ambiguity_pk}: {candidate_pk}")

    @staticmethod
    def _same_manual_decision(
        current: AmbiguityResolution | None,
        *,
        status: str,
        candidate_pk: str | None,
        resolved_text: str | None,
        reason: str | None,
        review_version: str,
    ) -> bool:
        if current is None:
            return False
        return (
            current.resolution_status == status
            and current.resolution_method == "HUMAN"
            and current.resolver_version == review_version
            and current.selected_candidate_pk == candidate_pk
            and current.resolved_text == resolved_text
            and (current.reason or None) == (reason or None)
        )

    def accept(
        self,
        *,
        ambiguity_pk: str,
        candidate_pk: str | None = None,
        resolved_text: str | None = None,
        reason: str | None = None,
    ) -> ManualReviewResult:
        ambiguity = self._require_current_ambiguity(ambiguity_pk)
        selected_candidate_pk: str | None = None
        accepted_text: str

        if candidate_pk is not None:
            candidate = self._candidate(ambiguity.ambiguity_pk, candidate_pk)
            selected_candidate_pk = candidate.candidate_pk
            accepted_text = candidate.candidate_text
            if resolved_text is not None and resolved_text.strip() != accepted_text:
                raise ValueError(
                    "When candidate_pk is supplied, resolved_text must exactly equal candidate_text"
                )
        else:
            accepted_text = (resolved_text or "").strip()
            if not accepted_text:
                raise ValueError("Manual acceptance requires candidate_pk or non-empty resolved_text")

        normalized_reason = reason.strip() if reason is not None and reason.strip() else None
        current = self.repository.get_current_ambiguity_resolution(ambiguity.ambiguity_pk)
        if self._same_manual_decision(
            current,
            status="MANUALLY_ACCEPTED",
            candidate_pk=selected_candidate_pk,
            resolved_text=accepted_text,
            reason=normalized_reason,
            review_version=self.review_version,
        ):
            assert current is not None
            return ManualReviewResult(resolution=current, reused=True)

        resolution = self.repository.create_ambiguity_resolution(
            ambiguity_pk=ambiguity.ambiguity_pk,
            resolution_status="MANUALLY_ACCEPTED",
            resolution_method="HUMAN",
            resolver_version=self.review_version,
            selected_candidate_pk=selected_candidate_pk,
            resolved_text=accepted_text,
            confidence=None,
            auto_resolution_eligible=False,
            reason=normalized_reason,
        )
        return ManualReviewResult(resolution=resolution, reused=False)

    def reject(
        self,
        *,
        ambiguity_pk: str,
        reason: str | None = None,
    ) -> ManualReviewResult:
        ambiguity = self._require_current_ambiguity(ambiguity_pk)
        normalized_reason = reason.strip() if reason is not None and reason.strip() else None
        current = self.repository.get_current_ambiguity_resolution(ambiguity.ambiguity_pk)
        if self._same_manual_decision(
            current,
            status="MANUALLY_REJECTED",
            candidate_pk=None,
            resolved_text=None,
            reason=normalized_reason,
            review_version=self.review_version,
        ):
            assert current is not None
            return ManualReviewResult(resolution=current, reused=True)

        resolution = self.repository.create_ambiguity_resolution(
            ambiguity_pk=ambiguity.ambiguity_pk,
            resolution_status="MANUALLY_REJECTED",
            resolution_method="HUMAN",
            resolver_version=self.review_version,
            selected_candidate_pk=None,
            resolved_text=None,
            confidence=None,
            auto_resolution_eligible=False,
            reason=normalized_reason,
        )
        return ManualReviewResult(resolution=resolution, reused=False)

    def list_queue(
        self,
        *,
        lecture_id: str,
        include_auto: bool = False,
        include_manual: bool = False,
    ) -> list[ReviewQueueItem]:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        segments = self.repository.list_transcript_segments(
            lecture_pk=lecture.lecture_pk,
            transcript_level="RAW",
        )
        segment_by_pk = {item.segment_pk: item for item in segments}

        result: list[ReviewQueueItem] = []
        for ambiguity in self.repository.list_transcript_ambiguities(lecture.lecture_pk):
            if ambiguity.detector_version != self.detector_version:
                continue
            current = self.repository.get_current_ambiguity_resolution(ambiguity.ambiguity_pk)
            current_status = current.resolution_status if current is not None else None
            effective_status = current_status or ambiguity.status
            if current_status in _CURRENT_MANUAL and not include_manual:
                continue
            if current_status == "AUTO_RESOLVED" and not include_auto:
                continue
            if current_status is None and effective_status not in {
                "DETECTED", "CANDIDATES_READY", "REVIEW_REQUIRED", "UNRESOLVED"
            }:
                continue
            if current_status is not None and current_status not in (
                _CURRENT_PENDING | _CURRENT_APPLIED | _CURRENT_MANUAL
            ):
                continue

            segment = segment_by_pk.get(ambiguity.segment_pk)
            if segment is None:
                raise ValueError(
                    f"RAW segment missing for current ambiguity: {ambiguity.ambiguity_pk}"
                )
            candidates = tuple(
                ReviewCandidate(
                    candidate_pk=item.candidate_pk,
                    candidate_text=item.candidate_text,
                    candidate_source=item.candidate_source,
                    rank=item.rank,
                    eligible_for_auto_resolution=bool(item.eligible_for_auto_resolution),
                )
                for item in self.repository.list_ambiguity_candidates(ambiguity.ambiguity_pk)
            )
            result.append(
                ReviewQueueItem(
                    ambiguity_pk=ambiguity.ambiguity_pk,
                    segment_pk=ambiguity.segment_pk,
                    segment_id=segment.segment_id,
                    raw_start_char=ambiguity.raw_start_char,
                    raw_end_char=ambiguity.raw_end_char,
                    raw_text=ambiguity.raw_text,
                    ambiguity_type=ambiguity.ambiguity_type,
                    ambiguity_family=(
                        "CODE_IDENTIFIER"
                        if ambiguity.detection_method == "DETERMINISTIC_PRIMARY_CODE_IDENTIFIER_EDIT"
                        else ambiguity.ambiguity_type
                    ),
                    detection_score=ambiguity.detection_score,
                    ambiguity_status=ambiguity.status,
                    current_resolution_pk=current.resolution_pk if current else None,
                    current_resolution_status=current_status,
                    current_resolved_text=current.resolved_text if current else None,
                    candidates=candidates,
                )
            )
        return result

    def resolved_view(self, *, lecture_id: str) -> ResolvedTranscriptView:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        raw_segments = self.repository.list_transcript_segments(
            lecture_pk=lecture.lecture_pk,
            transcript_level="RAW",
        )
        if not raw_segments:
            raise ValueError(f"No immutable RAW transcript exists for lecture: {lecture_id}")

        ambiguities = [
            item
            for item in self.repository.list_transcript_ambiguities(lecture.lecture_pk)
            if item.detector_version == self.detector_version
        ]
        ambiguities_by_segment: dict[str, list[TranscriptAmbiguity]] = {}
        current_resolutions: list[AmbiguityResolution] = []
        current_by_ambiguity: dict[str, AmbiguityResolution] = {}
        for ambiguity in ambiguities:
            ambiguities_by_segment.setdefault(ambiguity.segment_pk, []).append(ambiguity)
            current = self.repository.get_current_ambiguity_resolution(ambiguity.ambiguity_pk)
            if current is not None:
                current_by_ambiguity[ambiguity.ambiguity_pk] = current
                current_resolutions.append(current)

        view_segments: list[ResolvedTranscriptSegment] = []
        applied_total = 0
        pending_total = 0
        raw_preserving_total = 0
        for segment in raw_segments:
            overlays: list[ResolutionOverlay] = []
            pending: list[str] = []
            raw_preserving: list[str] = []
            for ambiguity in ambiguities_by_segment.get(segment.segment_pk, []):
                current = current_by_ambiguity.get(ambiguity.ambiguity_pk)
                if current is None:
                    pending.append(ambiguity.ambiguity_pk)
                    raw_preserving.append(ambiguity.ambiguity_pk)
                    continue
                if current.resolution_status in _CURRENT_APPLIED:
                    overlays.append(
                        ResolutionOverlay(
                            resolution_pk=current.resolution_pk,
                            raw_start_char=ambiguity.raw_start_char,
                            raw_end_char=ambiguity.raw_end_char,
                            raw_text=ambiguity.raw_text,
                            resolved_text=current.resolved_text,
                            resolution_status=current.resolution_status,
                        )
                    )
                elif current.resolution_status in _CURRENT_PENDING:
                    pending.append(ambiguity.ambiguity_pk)
                    raw_preserving.append(ambiguity.ambiguity_pk)
                elif current.resolution_status == "MANUALLY_REJECTED":
                    raw_preserving.append(ambiguity.ambiguity_pk)
                else:
                    raise ValueError(
                        "Unsupported current resolution status in resolved view: "
                        f"{current.resolution_status}"
                    )

            resolved_text = apply_resolution_overlays(segment.text, overlays)
            applied_pks = tuple(item.resolution_pk for item in overlays)
            view_segments.append(
                ResolvedTranscriptSegment(
                    segment_pk=segment.segment_pk,
                    segment_id=segment.segment_id,
                    start_sec=segment.start_sec,
                    end_sec=segment.end_sec,
                    language=segment.language,
                    raw_text=segment.text,
                    resolved_text=resolved_text,
                    applied_resolution_pks=applied_pks,
                    pending_ambiguity_pks=tuple(pending),
                    raw_preserving_ambiguity_pks=tuple(raw_preserving),
                )
            )
            applied_total += len(applied_pks)
            pending_total += len(pending)
            raw_preserving_total += len(raw_preserving)

        return ResolvedTranscriptView(
            lecture_id=lecture.lecture_id,
            lecture_pk=lecture.lecture_pk,
            detector_version=self.detector_version,
            view_version=self.view_version,
            raw_snapshot_hash=raw_transcript_snapshot_hash(raw_segments),
            resolution_snapshot_hash=resolution_snapshot_hash(current_resolutions),
            segment_count=len(view_segments),
            ambiguity_count=len(ambiguities),
            applied_resolution_count=applied_total,
            pending_ambiguity_count=pending_total,
            raw_preserving_ambiguity_count=raw_preserving_total,
            segments=tuple(view_segments),
            text="\n".join(item.resolved_text for item in view_segments),
        )
