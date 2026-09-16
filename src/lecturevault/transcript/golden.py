from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import shutil
from typing import Iterable

from lecturevault.db.models import AmbiguityResolution, GoldenTranscriptVersion, TranscriptAmbiguity
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.transcript.review import TranscriptReviewService, ResolvedTranscriptView
from lecturevault.transcript.snapshots import resolution_snapshot_hash


GOLDEN_PRODUCER_VERSION = "stage75-golden-v1"
GOLDEN_ARTIFACT_SCHEMA = "stage75-golden-artifact-v1"
_APPLIED_STATUSES = frozenset({"AUTO_RESOLVED", "MANUALLY_ACCEPTED"})


class GoldenTranscriptIntegrityError(RuntimeError):
    """Raised when an immutable Golden artifact no longer matches its frozen DB lineage."""


@dataclass(frozen=True)
class GoldenResolutionLineage:
    resolution_pk: str
    ambiguity_pk: str
    resolution_status: str
    resolution_method: str
    resolver_version: str
    selected_candidate_pk: str | None
    resolved_text: str
    segment_pk: str
    segment_id: str
    raw_start_char: int
    raw_end_char: int
    raw_text: str
    output_start_char: int
    output_end_char: int

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class GoldenTranscriptResult:
    lecture_id: str
    lecture_pk: str
    golden_pk: str
    version_number: int
    producer_version: str
    artifact_schema: str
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

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["applied_resolution_pks"] = list(self.applied_resolution_pks)
        return payload


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_bytes(payload: object) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


class GoldenTranscriptMaterializer:
    """Legacy Stage 7.5 materializer retained for immutable compatibility.

    Stage 7.5 used the product term "Golden Transcript" for what Stage 7.5.1 now
    calls the Canonical Transcript. Existing artifacts remain valid and immutable,
    but routine user-facing materialization should use CanonicalTranscriptMaterializer.

    The integrity rule remains unchanged: every current AUTO_RESOLVED and
    MANUALLY_ACCEPTED span is mandatory, while REVIEW_REQUIRED, UNRESOLVED and
    MANUALLY_REJECTED preserve RAW text. This class does not define human-verified
    Gold Reference Transcript semantics.
    """

    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        review_service: TranscriptReviewService,
        output_root: str | Path,
        producer_version: str = GOLDEN_PRODUCER_VERSION,
    ):
        self.repository = repository
        self.review_service = review_service
        self.output_root = Path(output_root).expanduser().resolve()
        self.producer_version = producer_version.strip()
        if not self.producer_version:
            raise ValueError("producer_version is required")

    def _current_accepted(
        self,
        *,
        lecture_pk: str,
    ) -> list[tuple[TranscriptAmbiguity, AmbiguityResolution]]:
        pairs: list[tuple[TranscriptAmbiguity, AmbiguityResolution]] = []
        for ambiguity in self.repository.list_transcript_ambiguities(lecture_pk):
            if ambiguity.detector_version != self.review_service.detector_version:
                continue
            current = self.repository.get_current_ambiguity_resolution(ambiguity.ambiguity_pk)
            if current is None or current.resolution_status not in _APPLIED_STATUSES:
                continue
            if not (current.resolved_text or ""):
                raise GoldenTranscriptIntegrityError(
                    f"Accepted resolution is missing resolved_text: {current.resolution_pk}"
                )
            pairs.append((ambiguity, current))
        return pairs

    @staticmethod
    def _lineage(
        *,
        view: ResolvedTranscriptView,
        accepted: Iterable[tuple[TranscriptAmbiguity, AmbiguityResolution]],
    ) -> tuple[list[GoldenResolutionLineage], list[AmbiguityResolution]]:
        accepted_by_segment: dict[str, list[tuple[TranscriptAmbiguity, AmbiguityResolution]]] = {}
        accepted_resolutions: list[AmbiguityResolution] = []
        for ambiguity, resolution in accepted:
            accepted_by_segment.setdefault(ambiguity.segment_pk, []).append((ambiguity, resolution))
            accepted_resolutions.append(resolution)

        lineage: list[GoldenResolutionLineage] = []
        global_offset = 0
        expected_view_pks: list[str] = []
        for segment_index, segment in enumerate(view.segments):
            pairs = sorted(
                accepted_by_segment.get(segment.segment_pk, []),
                key=lambda pair: (pair[0].raw_start_char, pair[0].raw_end_char, pair[1].resolution_pk),
            )
            cumulative_delta = 0
            previous_raw_end = -1
            segment_pks: list[str] = []
            for ambiguity, resolution in pairs:
                if ambiguity.raw_start_char < previous_raw_end:
                    raise GoldenTranscriptIntegrityError(
                        "Accepted Golden resolution spans overlap in immutable RAW transcript"
                    )
                previous_raw_end = ambiguity.raw_end_char
                if segment.raw_text[ambiguity.raw_start_char:ambiguity.raw_end_char] != ambiguity.raw_text:
                    raise GoldenTranscriptIntegrityError(
                        f"RAW provenance mismatch for accepted resolution {resolution.resolution_pk}"
                    )
                resolved_text = str(resolution.resolved_text)
                local_start = ambiguity.raw_start_char + cumulative_delta
                local_end = local_start + len(resolved_text)
                if segment.resolved_text[local_start:local_end] != resolved_text:
                    raise GoldenTranscriptIntegrityError(
                        "Resolved view omitted or altered an accepted correction: "
                        f"{resolution.resolution_pk}"
                    )
                lineage.append(
                    GoldenResolutionLineage(
                        resolution_pk=resolution.resolution_pk,
                        ambiguity_pk=ambiguity.ambiguity_pk,
                        resolution_status=resolution.resolution_status,
                        resolution_method=resolution.resolution_method,
                        resolver_version=resolution.resolver_version,
                        selected_candidate_pk=resolution.selected_candidate_pk,
                        resolved_text=resolved_text,
                        segment_pk=segment.segment_pk,
                        segment_id=segment.segment_id,
                        raw_start_char=ambiguity.raw_start_char,
                        raw_end_char=ambiguity.raw_end_char,
                        raw_text=ambiguity.raw_text,
                        output_start_char=global_offset + local_start,
                        output_end_char=global_offset + local_end,
                    )
                )
                segment_pks.append(resolution.resolution_pk)
                expected_view_pks.append(resolution.resolution_pk)
                cumulative_delta += len(resolved_text) - (
                    ambiguity.raw_end_char - ambiguity.raw_start_char
                )

            if tuple(segment_pks) != tuple(segment.applied_resolution_pks):
                raise GoldenTranscriptIntegrityError(
                    "Resolved view applied-resolution lineage does not exactly match current accepted resolutions "
                    f"for segment {segment.segment_id}"
                )
            global_offset += len(segment.resolved_text)
            if segment_index < len(view.segments) - 1:
                global_offset += 1  # Stage 7.4 joins segments with exactly one newline.

        if len(expected_view_pks) != view.applied_resolution_count:
            raise GoldenTranscriptIntegrityError(
                "Resolved view applied_resolution_count does not match accepted resolution lineage"
            )
        if view.text != "\n".join(segment.resolved_text for segment in view.segments):
            raise GoldenTranscriptIntegrityError("Resolved view text is inconsistent with its segments")
        for item in lineage:
            if view.text[item.output_start_char:item.output_end_char] != item.resolved_text:
                raise GoldenTranscriptIntegrityError(
                    f"Golden output span validation failed for {item.resolution_pk}"
                )
        return lineage, accepted_resolutions

    @staticmethod
    def _artifact_payload(
        *,
        view: ResolvedTranscriptView,
        version_number: int,
        producer_version: str,
        applied_resolution_snapshot_hash: str,
        lineage: list[GoldenResolutionLineage],
        text_sha256: str,
    ) -> dict:
        return {
            "schema_version": GOLDEN_ARTIFACT_SCHEMA,
            "lecture_id": view.lecture_id,
            "lecture_pk": view.lecture_pk,
            "version_number": version_number,
            "source_transcript_level": "RAW",
            "producer_version": producer_version,
            "detector_version": view.detector_version,
            "resolved_view_version": view.view_version,
            "raw_snapshot_hash": view.raw_snapshot_hash,
            # Golden version identity freezes the exact Stage 7.4 current-decision snapshot.
            # Any accepted-resolution change necessarily changes this hash; changes to
            # raw-preserving review state are also versioned for complete provenance.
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
                    "golden_text": segment.resolved_text,
                    "applied_resolution_pks": list(segment.applied_resolution_pks),
                    "pending_ambiguity_pks": list(segment.pending_ambiguity_pks),
                    "raw_preserving_ambiguity_pks": list(segment.raw_preserving_ambiguity_pks),
                }
                for segment in view.segments
            ],
            "text_artifact_file": "golden_transcript.txt",
            "text_sha256": text_sha256,
            "text": view.text,
        }

    def _validate_existing(
        self,
        *,
        existing: GoldenTranscriptVersion,
        view: ResolvedTranscriptView,
        applied_hash: str,
        lineage: list[GoldenResolutionLineage],
    ) -> GoldenTranscriptResult:
        artifact_path = Path(existing.artifact_path)
        if not artifact_path.is_file():
            raise GoldenTranscriptIntegrityError(
                f"Frozen Golden artifact is missing: {artifact_path}"
            )
        actual_sha = _sha256_file(artifact_path)
        if actual_sha != existing.sha256:
            raise GoldenTranscriptIntegrityError(
                f"Frozen Golden artifact SHA-256 mismatch: {artifact_path}"
            )
        try:
            payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise GoldenTranscriptIntegrityError(
                f"Frozen Golden artifact is not valid JSON: {artifact_path}"
            ) from exc
        expected_pks = [item.resolution_pk for item in lineage]
        checks = {
            "schema_version": GOLDEN_ARTIFACT_SCHEMA,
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
                    f"Frozen Golden artifact metadata mismatch for {key}: {artifact_path}"
                )
        text_file = payload.get("text_artifact_file")
        if not isinstance(text_file, str) or Path(text_file).name != text_file:
            raise GoldenTranscriptIntegrityError("Golden text_artifact_file must be a local filename")
        text_path = artifact_path.parent / text_file
        if not text_path.is_file():
            raise GoldenTranscriptIntegrityError(f"Frozen Golden text artifact is missing: {text_path}")
        text_sha = _sha256_file(text_path)
        if text_sha != payload.get("text_sha256"):
            raise GoldenTranscriptIntegrityError(f"Frozen Golden text SHA-256 mismatch: {text_path}")
        if text_path.read_text(encoding="utf-8") != view.text:
            raise GoldenTranscriptIntegrityError(f"Frozen Golden text content mismatch: {text_path}")

        links = self.repository.list_golden_transcript_resolution_links(existing.golden_pk)
        link_by_pk = {item.resolution_pk: item for item in links}
        if set(link_by_pk) != set(expected_pks):
            raise GoldenTranscriptIntegrityError("Frozen Golden DB lineage does not match applied resolutions")
        for item in lineage:
            link = link_by_pk[item.resolution_pk]
            if (
                link.output_start_char != item.output_start_char
                or link.output_end_char != item.output_end_char
            ):
                raise GoldenTranscriptIntegrityError(
                    f"Frozen Golden output span mismatch for {item.resolution_pk}"
                )

        return GoldenTranscriptResult(
            lecture_id=view.lecture_id,
            lecture_pk=view.lecture_pk,
            golden_pk=existing.golden_pk,
            version_number=existing.version_number,
            producer_version=existing.producer_version,
            artifact_schema=GOLDEN_ARTIFACT_SCHEMA,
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
        )

    def materialize(self, *, lecture_id: str) -> GoldenTranscriptResult:
        view = self.review_service.resolved_view(lecture_id=lecture_id)
        accepted_pairs = self._current_accepted(lecture_pk=view.lecture_pk)
        lineage, accepted_resolutions = self._lineage(view=view, accepted=accepted_pairs)
        applied_hash = resolution_snapshot_hash(accepted_resolutions)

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
        version_dir = lecture_root / f"golden_v{next_version:04d}"
        version_dir.parent.mkdir(parents=True, exist_ok=True)
        try:
            version_dir.mkdir(parents=False, exist_ok=False)
        except FileExistsError as exc:
            raise GoldenTranscriptIntegrityError(
                f"Refusing to overwrite an existing Golden version directory: {version_dir}"
            ) from exc

        text_path = version_dir / "golden_transcript.txt"
        artifact_path = version_dir / "golden_transcript.json"
        try:
            text_bytes = view.text.encode("utf-8")
            with text_path.open("xb") as handle:
                handle.write(text_bytes)
            text_sha = _sha256_bytes(text_bytes)
            payload = self._artifact_payload(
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
            golden = self.repository.create_golden_transcript_version(
                lecture_pk=view.lecture_pk,
                raw_snapshot_hash=view.raw_snapshot_hash,
                resolution_snapshot_hash=view.resolution_snapshot_hash,
                artifact_path=artifact_path,
                sha256=artifact_sha,
                producer_version=self.producer_version,
                resolution_pks=[item.resolution_pk for item in lineage],
                resolution_output_spans=spans,
            )
            if golden.version_number != next_version or Path(golden.artifact_path) != artifact_path.resolve():
                raise GoldenTranscriptIntegrityError(
                    "Golden DB version allocation changed during materialization; refusing ambiguous artifact state"
                )
        except Exception:
            # The version directory was created exclusively by this call. If DB/file
            # materialization fails, remove the incomplete unpublished artifact rather
            # than leaving something that looks like an immutable Golden version.
            shutil.rmtree(version_dir, ignore_errors=True)
            raise

        return GoldenTranscriptResult(
            lecture_id=view.lecture_id,
            lecture_pk=view.lecture_pk,
            golden_pk=golden.golden_pk,
            version_number=golden.version_number,
            producer_version=self.producer_version,
            artifact_schema=GOLDEN_ARTIFACT_SCHEMA,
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
            sha256=golden.sha256,
            text_sha256=text_sha,
            applied_resolution_pks=tuple(item.resolution_pk for item in lineage),
            reused=False,
        )
