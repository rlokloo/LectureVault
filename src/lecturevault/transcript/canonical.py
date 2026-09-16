from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import shutil
from typing import Iterable

from lecturevault.db.models import AmbiguityResolution, GoldenTranscriptVersion
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.transcript.golden import (
    GOLDEN_ARTIFACT_SCHEMA,
    GOLDEN_PRODUCER_VERSION,
    GoldenResolutionLineage,
    GoldenTranscriptIntegrityError,
    GoldenTranscriptMaterializer,
    _json_bytes,
    _sha256_bytes,
    _sha256_file,
)
from lecturevault.transcript.review import ResolvedTranscriptView, TranscriptReviewService
from lecturevault.transcript.snapshots import resolution_snapshot_hash


CANONICAL_PRODUCER_VERSION = "stage751-canonical-v1"
CANONICAL_ARTIFACT_SCHEMA = "stage751-canonical-artifact-v1"
CANONICAL_ARTIFACT_KIND = "CANONICAL_TRANSCRIPT"
LEGACY_CANONICAL_EQUIVALENT_KIND = "LEGACY_GOLDEN_EQUIVALENT"
LEGACY_STORAGE_BACKEND = "golden_transcript_versions"


@dataclass(frozen=True)
class CanonicalTranscriptResult:
    lecture_id: str
    lecture_pk: str
    canonical_pk: str
    version_number: int
    producer_version: str
    artifact_schema: str
    artifact_kind: str
    detector_version: str
    view_version: str
    raw_snapshot_hash: str
    applied_resolution_snapshot_hash: str
    source_resolution_snapshot_hash: str
    segment_count: int
    ambiguity_count: int
    applied_resolution_count: int
    pending_ambiguity_count: int
    raw_preserving_ambiguity_count: int
    artifact_path: str
    text_path: str
    sha256: str
    text_sha256: str
    applied_resolution_pks: tuple[str, ...]
    reused: bool
    legacy_source: bool
    canonical_equivalent: bool = True
    storage_backend: str = LEGACY_STORAGE_BACKEND

    @property
    def golden_pk(self) -> str:
        """Legacy storage PK alias. The DB schema remains v7 for compatibility."""
        return self.canonical_pk

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["applied_resolution_pks"] = list(self.applied_resolution_pks)
        payload["legacy_storage_pk"] = self.canonical_pk
        payload["gold_reference"] = False
        return payload


def classify_canonical_version(version: GoldenTranscriptVersion) -> tuple[str, bool]:
    """Return (artifact_kind, legacy_source) without mutating legacy history."""
    if version.producer_version == CANONICAL_PRODUCER_VERSION:
        return CANONICAL_ARTIFACT_KIND, False
    if version.producer_version == GOLDEN_PRODUCER_VERSION:
        return LEGACY_CANONICAL_EQUIVALENT_KIND, True
    return "UNKNOWN_LEGACY_TRANSCRIPT_ARTIFACT", True


class CanonicalTranscriptMaterializer:
    """Stage 7.5.1 canonical transcript compatibility materializer.

    Canonical Transcript is the normal system output used by LectureVault. It is
    *not* a human-verified gold reference. The entire lecture is materialized from
    immutable RAW plus every current AUTO_RESOLVED / MANUALLY_ACCEPTED overlay for
    the authoritative detector. REVIEW_REQUIRED, UNRESOLVED and
    MANUALLY_REJECTED states preserve RAW.

    Stage 7.5 artifacts already stored under the legacy ``golden_*`` naming are
    immutable history. If such an artifact has the exact current RAW + resolution
    snapshot, it is validated and reused as a canonical-equivalent artifact rather
    than copied, renamed or overwritten. New snapshots are written under
    ``canonical_vNNNN`` while still using the v7 legacy DB tables internally.
    """

    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        review_service: TranscriptReviewService,
        output_root: str | Path,
        legacy_output_root: str | Path | None = None,
        producer_version: str = CANONICAL_PRODUCER_VERSION,
    ):
        self.repository = repository
        self.review_service = review_service
        self.output_root = Path(output_root).expanduser().resolve()
        self.legacy_output_root = (
            Path(legacy_output_root).expanduser().resolve()
            if legacy_output_root is not None
            else self.output_root.parent / "golden"
        )
        self.producer_version = producer_version.strip()
        if not self.producer_version:
            raise ValueError("producer_version is required")
        # Reuse the already-tested Stage 7.5 accepted-overlay and lineage invariants.
        self._legacy_validator = GoldenTranscriptMaterializer(
            repository=repository,
            review_service=review_service,
            output_root=self.legacy_output_root,
        )

    def _current_state(
        self, *, lecture_id: str
    ) -> tuple[
        ResolvedTranscriptView,
        list[GoldenResolutionLineage],
        list[AmbiguityResolution],
        str,
    ]:
        view = self.review_service.resolved_view(lecture_id=lecture_id)
        accepted_pairs = self._legacy_validator._current_accepted(lecture_pk=view.lecture_pk)
        lineage, accepted_resolutions = self._legacy_validator._lineage(
            view=view,
            accepted=accepted_pairs,
        )
        applied_hash = resolution_snapshot_hash(accepted_resolutions)
        return view, lineage, accepted_resolutions, applied_hash

    @staticmethod
    def _native_payload(
        *,
        view: ResolvedTranscriptView,
        version_number: int,
        producer_version: str,
        applied_resolution_snapshot_hash: str,
        lineage: list[GoldenResolutionLineage],
        text_sha256: str,
    ) -> dict:
        return {
            "schema_version": CANONICAL_ARTIFACT_SCHEMA,
            "artifact_kind": CANONICAL_ARTIFACT_KIND,
            "purpose": "SYSTEM_CANONICAL_TRANSCRIPT",
            "gold_reference": False,
            "human_verified_reference": False,
            "lecture_id": view.lecture_id,
            "lecture_pk": view.lecture_pk,
            "version_number": version_number,
            "source_transcript_level": "RAW",
            "producer_version": producer_version,
            "detector_version": view.detector_version,
            "resolved_view_version": view.view_version,
            "raw_snapshot_hash": view.raw_snapshot_hash,
            "resolution_snapshot_hash": view.resolution_snapshot_hash,
            "applied_resolution_snapshot_hash": applied_resolution_snapshot_hash,
            "segment_count": view.segment_count,
            "ambiguity_count": view.ambiguity_count,
            "applied_resolution_count": view.applied_resolution_count,
            "pending_ambiguity_count": view.pending_ambiguity_count,
            "raw_preserving_ambiguity_count": view.raw_preserving_ambiguity_count,
            "applied_resolution_pks": [item.resolution_pk for item in lineage],
            "applied_resolutions": [item.to_dict() for item in lineage],
            "segments": [
                {
                    "segment_pk": segment.segment_pk,
                    "segment_id": segment.segment_id,
                    "start_sec": segment.start_sec,
                    "end_sec": segment.end_sec,
                    "language": segment.language,
                    "raw_text": segment.raw_text,
                    "canonical_text": segment.resolved_text,
                    "applied_resolution_pks": list(segment.applied_resolution_pks),
                    "pending_ambiguity_pks": list(segment.pending_ambiguity_pks),
                    "raw_preserving_ambiguity_pks": list(segment.raw_preserving_ambiguity_pks),
                }
                for segment in view.segments
            ],
            "text_artifact_file": "canonical_transcript.txt",
            "text_sha256": text_sha256,
            "text": view.text,
        }

    def _from_legacy_result(self, result) -> CanonicalTranscriptResult:
        return CanonicalTranscriptResult(
            lecture_id=result.lecture_id,
            lecture_pk=result.lecture_pk,
            canonical_pk=result.golden_pk,
            version_number=result.version_number,
            producer_version=result.producer_version,
            artifact_schema=result.artifact_schema,
            artifact_kind=LEGACY_CANONICAL_EQUIVALENT_KIND,
            detector_version=result.detector_version,
            view_version=result.view_version,
            raw_snapshot_hash=result.raw_snapshot_hash,
            applied_resolution_snapshot_hash=result.applied_resolution_snapshot_hash,
            source_resolution_snapshot_hash=result.source_resolution_snapshot_hash,
            segment_count=result.segment_count,
            ambiguity_count=result.ambiguity_count,
            applied_resolution_count=result.applied_resolution_count,
            pending_ambiguity_count=result.pending_ambiguity_count,
            raw_preserving_ambiguity_count=result.raw_preserving_ambiguity_count,
            artifact_path=result.artifact_path,
            text_path=result.text_path,
            sha256=result.sha256,
            text_sha256=result.text_sha256,
            applied_resolution_pks=result.applied_resolution_pks,
            reused=True,
            legacy_source=True,
        )

    def _validate_native_existing(
        self,
        *,
        existing: GoldenTranscriptVersion,
        view: ResolvedTranscriptView,
        applied_hash: str,
        lineage: list[GoldenResolutionLineage],
    ) -> CanonicalTranscriptResult:
        artifact_path = Path(existing.artifact_path)
        if not artifact_path.is_file():
            raise GoldenTranscriptIntegrityError(
                f"Frozen Canonical artifact is missing: {artifact_path}"
            )
        actual_sha = _sha256_file(artifact_path)
        if actual_sha != existing.sha256:
            raise GoldenTranscriptIntegrityError(
                f"Frozen Canonical artifact SHA-256 mismatch: {artifact_path}"
            )
        try:
            payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise GoldenTranscriptIntegrityError(
                f"Frozen Canonical artifact is not valid JSON: {artifact_path}"
            ) from exc

        expected_pks = [item.resolution_pk for item in lineage]
        checks = {
            "schema_version": CANONICAL_ARTIFACT_SCHEMA,
            "artifact_kind": CANONICAL_ARTIFACT_KIND,
            "purpose": "SYSTEM_CANONICAL_TRANSCRIPT",
            "gold_reference": False,
            "human_verified_reference": False,
            "lecture_id": view.lecture_id,
            "lecture_pk": view.lecture_pk,
            "version_number": existing.version_number,
            "producer_version": existing.producer_version,
            "raw_snapshot_hash": view.raw_snapshot_hash,
            "resolution_snapshot_hash": view.resolution_snapshot_hash,
            "applied_resolution_snapshot_hash": applied_hash,
            "text": view.text,
            "applied_resolution_pks": expected_pks,
        }
        for key, expected in checks.items():
            if payload.get(key) != expected:
                raise GoldenTranscriptIntegrityError(
                    f"Frozen Canonical artifact metadata mismatch for {key}: {artifact_path}"
                )

        text_file = payload.get("text_artifact_file")
        if not isinstance(text_file, str) or Path(text_file).name != text_file:
            raise GoldenTranscriptIntegrityError(
                "Canonical text_artifact_file must be a local filename"
            )
        text_path = artifact_path.parent / text_file
        if not text_path.is_file():
            raise GoldenTranscriptIntegrityError(
                f"Frozen Canonical text artifact is missing: {text_path}"
            )
        text_sha = _sha256_file(text_path)
        if text_sha != payload.get("text_sha256"):
            raise GoldenTranscriptIntegrityError(
                f"Frozen Canonical text SHA-256 mismatch: {text_path}"
            )
        if text_path.read_text(encoding="utf-8") != view.text:
            raise GoldenTranscriptIntegrityError(
                f"Frozen Canonical text content mismatch: {text_path}"
            )

        links = self.repository.list_golden_transcript_resolution_links(existing.golden_pk)
        link_by_pk = {item.resolution_pk: item for item in links}
        if set(link_by_pk) != set(expected_pks):
            raise GoldenTranscriptIntegrityError(
                "Frozen Canonical DB lineage does not match applied resolutions"
            )
        for item in lineage:
            link = link_by_pk[item.resolution_pk]
            if (
                link.output_start_char != item.output_start_char
                or link.output_end_char != item.output_end_char
            ):
                raise GoldenTranscriptIntegrityError(
                    f"Frozen Canonical output span mismatch for {item.resolution_pk}"
                )

        return CanonicalTranscriptResult(
            lecture_id=view.lecture_id,
            lecture_pk=view.lecture_pk,
            canonical_pk=existing.golden_pk,
            version_number=existing.version_number,
            producer_version=existing.producer_version,
            artifact_schema=CANONICAL_ARTIFACT_SCHEMA,
            artifact_kind=CANONICAL_ARTIFACT_KIND,
            detector_version=view.detector_version,
            view_version=view.view_version,
            raw_snapshot_hash=view.raw_snapshot_hash,
            applied_resolution_snapshot_hash=applied_hash,
            source_resolution_snapshot_hash=view.resolution_snapshot_hash,
            segment_count=view.segment_count,
            ambiguity_count=view.ambiguity_count,
            applied_resolution_count=view.applied_resolution_count,
            pending_ambiguity_count=view.pending_ambiguity_count,
            raw_preserving_ambiguity_count=view.raw_preserving_ambiguity_count,
            artifact_path=str(artifact_path),
            text_path=str(text_path),
            sha256=existing.sha256,
            text_sha256=text_sha,
            applied_resolution_pks=tuple(expected_pks),
            reused=True,
            legacy_source=False,
        )

    def _validate_existing(
        self,
        *,
        existing: GoldenTranscriptVersion,
        view: ResolvedTranscriptView,
        applied_hash: str,
        lineage: list[GoldenResolutionLineage],
    ) -> CanonicalTranscriptResult:
        if existing.producer_version == GOLDEN_PRODUCER_VERSION:
            legacy = self._legacy_validator._validate_existing(
                existing=existing,
                view=view,
                applied_hash=applied_hash,
                lineage=lineage,
            )
            return self._from_legacy_result(legacy)
        if existing.producer_version == CANONICAL_PRODUCER_VERSION:
            return self._validate_native_existing(
                existing=existing,
                view=view,
                applied_hash=applied_hash,
                lineage=lineage,
            )
        raise GoldenTranscriptIntegrityError(
            "Existing transcript version uses an unknown producer for the same snapshot: "
            f"{existing.producer_version}"
        )

    def materialize(self, *, lecture_id: str) -> CanonicalTranscriptResult:
        view, lineage, accepted_resolutions, applied_hash = self._current_state(
            lecture_id=lecture_id
        )
        versions = self.repository.list_golden_transcript_versions(view.lecture_pk)
        for existing in versions:
            if (
                existing.raw_snapshot_hash == view.raw_snapshot_hash
                and existing.resolution_snapshot_hash == view.resolution_snapshot_hash
            ):
                return self._validate_existing(
                    existing=existing,
                    view=view,
                    applied_hash=applied_hash,
                    lineage=lineage,
                )

        next_version = max((item.version_number for item in versions), default=0) + 1
        lecture_root = self.output_root / view.lecture_id
        version_dir = lecture_root / f"canonical_v{next_version:04d}"
        version_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            version_dir.mkdir(parents=False, exist_ok=False)
        except FileExistsError as exc:
            raise GoldenTranscriptIntegrityError(
                f"Refusing to overwrite an existing Canonical version directory: {version_dir}"
            ) from exc

        text_path = version_dir / "canonical_transcript.txt"
        artifact_path = version_dir / "canonical_transcript.json"
        try:
            text_bytes = view.text.encode("utf-8")
            with text_path.open("xb") as handle:
                handle.write(text_bytes)
            text_sha = _sha256_bytes(text_bytes)
            payload = self._native_payload(
                view=view,
                version_number=next_version,
                producer_version=self.producer_version,
                applied_resolution_snapshot_hash=applied_hash,
                lineage=lineage,
                text_sha256=text_sha,
            )
            artifact_bytes = _json_bytes(payload)
            with artifact_path.open("xb") as handle:
                handle.write(artifact_bytes)
            artifact_sha = _sha256_bytes(artifact_bytes)

            spans = {
                item.resolution_pk: (item.output_start_char, item.output_end_char)
                for item in lineage
            }
            stored = self.repository.create_golden_transcript_version(
                lecture_pk=view.lecture_pk,
                raw_snapshot_hash=view.raw_snapshot_hash,
                resolution_snapshot_hash=view.resolution_snapshot_hash,
                artifact_path=artifact_path,
                sha256=artifact_sha,
                producer_version=self.producer_version,
                resolution_pks=[item.resolution_pk for item in lineage],
                resolution_output_spans=spans,
            )
            if stored.version_number != next_version or Path(stored.artifact_path) != artifact_path.resolve():
                raise GoldenTranscriptIntegrityError(
                    "Canonical DB version allocation changed during materialization; "
                    "refusing ambiguous artifact state"
                )
        except Exception:
            shutil.rmtree(version_dir, ignore_errors=True)
            raise

        return CanonicalTranscriptResult(
            lecture_id=view.lecture_id,
            lecture_pk=view.lecture_pk,
            canonical_pk=stored.golden_pk,
            version_number=stored.version_number,
            producer_version=self.producer_version,
            artifact_schema=CANONICAL_ARTIFACT_SCHEMA,
            artifact_kind=CANONICAL_ARTIFACT_KIND,
            detector_version=view.detector_version,
            view_version=view.view_version,
            raw_snapshot_hash=view.raw_snapshot_hash,
            applied_resolution_snapshot_hash=applied_hash,
            source_resolution_snapshot_hash=view.resolution_snapshot_hash,
            segment_count=view.segment_count,
            ambiguity_count=view.ambiguity_count,
            applied_resolution_count=view.applied_resolution_count,
            pending_ambiguity_count=view.pending_ambiguity_count,
            raw_preserving_ambiguity_count=view.raw_preserving_ambiguity_count,
            artifact_path=str(artifact_path.resolve()),
            text_path=str(text_path.resolve()),
            sha256=artifact_sha,
            text_sha256=text_sha,
            applied_resolution_pks=tuple(item.resolution_pk for item in lineage),
            reused=False,
            legacy_source=False,
        )
