from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from lecturevault.db.models import GoldenTranscriptVersion

if TYPE_CHECKING:
    from lecturevault.db.repository import LectureVaultRepository


EVIDENCE_LOCATOR_VERSION = "stage81-canonical-evidence-v1"


class CanonicalEvidenceIntegrityError(RuntimeError):
    """Raised when frozen Canonical evidence no longer matches its immutable provenance."""


class CanonicalEvidenceLocationError(ValueError):
    """Raised when a requested excerpt/span cannot be located exactly and unambiguously."""


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _require_sha256(value: object, *, field: str) -> str:
    normalized = str(value or "").strip().lower()
    if len(normalized) != 64 or any(ch not in "0123456789abcdef" for ch in normalized):
        raise CanonicalEvidenceIntegrityError(f"Canonical {field} is not a valid SHA-256")
    return normalized


@dataclass(frozen=True)
class CanonicalSegmentEvidence:
    segment_pk: str
    segment_id: str
    ordinal: int
    language: str | None
    start_sec: float
    end_sec: float
    start_char: int
    end_char: int
    text: str
    pending_ambiguity_pks: tuple[str, ...]
    raw_preserving_ambiguity_pks: tuple[str, ...]

    def contains(self, start_char: int, end_char: int) -> bool:
        return self.start_char <= start_char < end_char <= self.end_char


@dataclass(frozen=True)
class CanonicalEvidenceLocation:
    canonical_pk: str
    canonical_text_sha256: str
    segment_id: str
    start_char: int
    end_char: int
    segment_start_char: int
    segment_end_char: int
    excerpt: str
    start_sec: float
    end_sec: float
    locator_version: str = EVIDENCE_LOCATOR_VERSION

    @property
    def source_sha256(self) -> str:
        return self.canonical_text_sha256

    def locator_payload(self) -> dict:
        return {
            "locator_version": self.locator_version,
            "coordinate_system": "CANONICAL_TEXT_UTF8_DECODED_PYTHON_CHAR",
            "span_semantics": "HALF_OPEN",
            "timestamp_semantics": "SOURCE_CHUNK_ENVELOPE",
            "canonical_pk": self.canonical_pk,
            "canonical_text_sha256": self.canonical_text_sha256,
            "segment_id": self.segment_id,
            "start_char": self.start_char,
            "end_char": self.end_char,
            "segment_start_char": self.segment_start_char,
            "segment_end_char": self.segment_end_char,
            "start_sec": self.start_sec,
            "end_sec": self.end_sec,
        }

    def locator_json(self) -> str:
        return json.dumps(self.locator_payload(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True)
class CanonicalEvidenceDocument:
    canonical_pk: str
    lecture_pk: str
    version_number: int
    producer_version: str
    artifact_schema: str
    artifact_path: str
    artifact_sha256: str
    text_path: str
    text_sha256: str
    text: str
    segments: tuple[CanonicalSegmentEvidence, ...]

    def segment(self, segment_id: str) -> CanonicalSegmentEvidence:
        normalized = segment_id.strip()
        for item in self.segments:
            if item.segment_id == normalized:
                return item
        raise CanonicalEvidenceLocationError(f"Canonical segment not found: {segment_id}")

    def locate_span(
        self,
        *,
        start_char: int,
        end_char: int,
        expected_excerpt: str | None = None,
        segment_id: str | None = None,
    ) -> CanonicalEvidenceLocation:
        start = int(start_char)
        end = int(end_char)
        if start < 0 or end <= start or end > len(self.text):
            raise CanonicalEvidenceLocationError(
                f"Canonical evidence span is out of bounds: [{start}, {end}) for text length {len(self.text)}"
            )

        matches = [item for item in self.segments if item.contains(start, end)]
        if len(matches) != 1:
            raise CanonicalEvidenceLocationError(
                "Canonical evidence must fall completely within exactly one segment; "
                "cross-segment/newline spans are not accepted"
            )
        segment = matches[0]
        if segment_id is not None and segment.segment_id != segment_id.strip():
            raise CanonicalEvidenceLocationError(
                f"Canonical evidence segment mismatch: expected={segment_id}, actual={segment.segment_id}"
            )

        excerpt = self.text[start:end]
        if expected_excerpt is not None and excerpt != expected_excerpt:
            raise CanonicalEvidenceLocationError(
                "Canonical evidence excerpt does not exactly equal the pinned text slice"
            )

        local_start = start - segment.start_char
        local_end = end - segment.start_char
        if segment.text[local_start:local_end] != excerpt:
            raise CanonicalEvidenceIntegrityError(
                f"Canonical segment/global coordinate mismatch for segment {segment.segment_id}"
            )

        return CanonicalEvidenceLocation(
            canonical_pk=self.canonical_pk,
            canonical_text_sha256=self.text_sha256,
            segment_id=segment.segment_id,
            start_char=start,
            end_char=end,
            segment_start_char=local_start,
            segment_end_char=local_end,
            excerpt=excerpt,
            start_sec=segment.start_sec,
            end_sec=segment.end_sec,
        )

    def find_exact(
        self,
        *,
        excerpt: str,
        segment_id: str | None = None,
        occurrence: int | None = None,
    ) -> CanonicalEvidenceLocation:
        if not isinstance(excerpt, str) or not excerpt.strip():
            raise CanonicalEvidenceLocationError("Canonical evidence excerpt must be non-empty")
        if occurrence is not None and int(occurrence) <= 0:
            raise CanonicalEvidenceLocationError("occurrence must be a positive 1-based integer")

        segments = (self.segment(segment_id),) if segment_id is not None else self.segments
        candidates: list[tuple[int, int, str]] = []
        for segment in segments:
            cursor = 0
            while True:
                local = segment.text.find(excerpt, cursor)
                if local < 0:
                    break
                start = segment.start_char + local
                candidates.append((start, start + len(excerpt), segment.segment_id))
                cursor = local + 1

        if not candidates:
            scope = f"segment {segment_id}" if segment_id is not None else "Canonical transcript"
            raise CanonicalEvidenceLocationError(f"Exact excerpt was not found in {scope}")

        if occurrence is None:
            if len(candidates) != 1:
                raise CanonicalEvidenceLocationError(
                    f"Exact excerpt is ambiguous: {len(candidates)} matches; provide occurrence"
                )
            selected = candidates[0]
        else:
            index = int(occurrence) - 1
            if index >= len(candidates):
                raise CanonicalEvidenceLocationError(
                    f"occurrence {occurrence} exceeds {len(candidates)} exact matches"
                )
            selected = candidates[index]

        return self.locate_span(
            start_char=selected[0],
            end_char=selected[1],
            expected_excerpt=excerpt,
            segment_id=selected[2],
        )


class CanonicalEvidenceLocator:
    """Read-only exact locator over one immutable Canonical Transcript version."""

    def __init__(self, document: CanonicalEvidenceDocument):
        self.document = document

    @classmethod
    def from_extraction_run(
        cls,
        *,
        repository: LectureVaultRepository,
        run_pk: str,
    ) -> "CanonicalEvidenceLocator":
        run = repository.get_claim_extraction_run(run_pk)
        if run is None:
            raise KeyError(f"Claim extraction run not found: {run_pk}")
        canonical = repository.get_golden_transcript_version(run.canonical_pk)
        if canonical is None:
            raise KeyError(f"Canonical transcript not found: {run.canonical_pk}")
        if canonical.lecture_pk != run.lecture_pk:
            raise CanonicalEvidenceIntegrityError(
                "Extraction run Canonical belongs to a different lecture"
            )
        if canonical.sha256.lower() != run.canonical_sha256.lower():
            raise CanonicalEvidenceIntegrityError(
                "Extraction run Canonical artifact SHA-256 no longer matches its pinned provenance"
            )
        return cls(
            load_canonical_evidence_document(
                canonical,
                expected_text_sha256=run.canonical_text_sha256,
            )
        )

    def locate_span(self, **kwargs) -> CanonicalEvidenceLocation:
        return self.document.locate_span(**kwargs)

    def find_exact(self, **kwargs) -> CanonicalEvidenceLocation:
        return self.document.find_exact(**kwargs)


def load_canonical_evidence_document(
    version: GoldenTranscriptVersion,
    *,
    expected_text_sha256: str | None = None,
) -> CanonicalEvidenceDocument:
    artifact_path = Path(version.artifact_path)
    if not artifact_path.is_file():
        raise CanonicalEvidenceIntegrityError(
            f"Frozen Canonical artifact is missing: {artifact_path}"
        )
    actual_artifact_sha = _sha256_file(artifact_path)
    if actual_artifact_sha != version.sha256.lower():
        raise CanonicalEvidenceIntegrityError(
            f"Frozen Canonical artifact SHA-256 mismatch: {artifact_path}"
        )

    try:
        payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CanonicalEvidenceIntegrityError(
            f"Frozen Canonical artifact is not valid UTF-8 JSON: {artifact_path}"
        ) from exc
    if not isinstance(payload, dict):
        raise CanonicalEvidenceIntegrityError("Canonical artifact root must be a JSON object")

    if str(payload.get("lecture_pk", "")) != version.lecture_pk:
        raise CanonicalEvidenceIntegrityError("Canonical artifact lecture_pk does not match DB provenance")
    if int(payload.get("version_number", -1)) != int(version.version_number):
        raise CanonicalEvidenceIntegrityError("Canonical artifact version_number does not match DB provenance")
    if str(payload.get("producer_version", "")) != version.producer_version:
        raise CanonicalEvidenceIntegrityError("Canonical artifact producer_version does not match DB provenance")

    text = payload.get("text")
    if not isinstance(text, str):
        raise CanonicalEvidenceIntegrityError("Canonical artifact is missing string text")
    payload_text_sha = _require_sha256(payload.get("text_sha256"), field="text_sha256")
    actual_text_sha = _sha256_bytes(text.encode("utf-8"))
    if payload_text_sha != actual_text_sha:
        raise CanonicalEvidenceIntegrityError("Canonical artifact text SHA-256 does not match embedded text")
    if expected_text_sha256 is not None:
        expected = _require_sha256(expected_text_sha256, field="expected_text_sha256")
        if actual_text_sha != expected:
            raise CanonicalEvidenceIntegrityError(
                "Canonical text SHA-256 does not match extraction-run provenance"
            )

    text_file = payload.get("text_artifact_file")
    if not isinstance(text_file, str) or not text_file or Path(text_file).name != text_file:
        raise CanonicalEvidenceIntegrityError(
            "Canonical text_artifact_file must be a local filename"
        )
    text_path = artifact_path.parent / text_file
    if not text_path.is_file():
        raise CanonicalEvidenceIntegrityError(
            f"Frozen Canonical text artifact is missing: {text_path}"
        )
    text_bytes = text_path.read_bytes()
    if _sha256_bytes(text_bytes) != actual_text_sha:
        raise CanonicalEvidenceIntegrityError(
            f"Frozen Canonical text artifact SHA-256 mismatch: {text_path}"
        )
    try:
        text_file_value = text_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CanonicalEvidenceIntegrityError(
            f"Frozen Canonical text artifact is not UTF-8: {text_path}"
        ) from exc
    if text_file_value != text:
        raise CanonicalEvidenceIntegrityError(
            "Canonical JSON text and text artifact contents differ"
        )

    raw_segments = payload.get("segments")
    if not isinstance(raw_segments, list) or not raw_segments:
        raise CanonicalEvidenceIntegrityError("Canonical artifact must contain at least one segment")
    declared_count = payload.get("segment_count")
    if declared_count is not None and int(declared_count) != len(raw_segments):
        raise CanonicalEvidenceIntegrityError("Canonical artifact segment_count is inconsistent")

    segments: list[CanonicalSegmentEvidence] = []
    reconstructed: list[str] = []
    seen_ids: set[str] = set()
    global_offset = 0
    for ordinal, raw in enumerate(raw_segments):
        if not isinstance(raw, dict):
            raise CanonicalEvidenceIntegrityError("Canonical segment entry must be a JSON object")
        segment_id = str(raw.get("segment_id", "")).strip()
        segment_pk = str(raw.get("segment_pk", "")).strip()
        if not segment_id or not segment_pk:
            raise CanonicalEvidenceIntegrityError("Canonical segment requires segment_id and segment_pk")
        if segment_id in seen_ids:
            raise CanonicalEvidenceIntegrityError(f"Duplicate Canonical segment_id: {segment_id}")
        seen_ids.add(segment_id)

        segment_text = raw.get("canonical_text")
        if segment_text is None:
            segment_text = raw.get("golden_text")
        if not isinstance(segment_text, str):
            raise CanonicalEvidenceIntegrityError(
                f"Canonical segment lacks canonical/golden text: {segment_id}"
            )
        try:
            start_sec = float(raw["start_sec"])
            end_sec = float(raw["end_sec"])
        except (KeyError, TypeError, ValueError) as exc:
            raise CanonicalEvidenceIntegrityError(
                f"Canonical segment has invalid time envelope: {segment_id}"
            ) from exc
        if start_sec < 0 or end_sec < start_sec:
            raise CanonicalEvidenceIntegrityError(
                f"Canonical segment has invalid time envelope: {segment_id}"
            )

        start_char = global_offset
        end_char = start_char + len(segment_text)
        pending = tuple(str(item) for item in (raw.get("pending_ambiguity_pks") or []))
        raw_preserving = tuple(str(item) for item in (raw.get("raw_preserving_ambiguity_pks") or []))
        language_value = raw.get("language")
        segments.append(
            CanonicalSegmentEvidence(
                segment_pk=segment_pk,
                segment_id=segment_id,
                ordinal=ordinal,
                language=None if language_value is None else str(language_value),
                start_sec=start_sec,
                end_sec=end_sec,
                start_char=start_char,
                end_char=end_char,
                text=segment_text,
                pending_ambiguity_pks=pending,
                raw_preserving_ambiguity_pks=raw_preserving,
            )
        )
        reconstructed.append(segment_text)
        global_offset = end_char + (1 if ordinal < len(raw_segments) - 1 else 0)

    reconstructed_text = "\n".join(reconstructed)
    if reconstructed_text != text:
        raise CanonicalEvidenceIntegrityError(
            "Canonical whole text is not the exact one-newline join of its segment texts"
        )
    for segment in segments:
        if text[segment.start_char:segment.end_char] != segment.text:
            raise CanonicalEvidenceIntegrityError(
                f"Canonical segment/global offsets are inconsistent: {segment.segment_id}"
            )

    return CanonicalEvidenceDocument(
        canonical_pk=version.golden_pk,
        lecture_pk=version.lecture_pk,
        version_number=version.version_number,
        producer_version=version.producer_version,
        artifact_schema=str(payload.get("schema_version", "")),
        artifact_path=str(artifact_path.resolve()),
        artifact_sha256=actual_artifact_sha,
        text_path=str(text_path.resolve()),
        text_sha256=actual_text_sha,
        text=text,
        segments=tuple(segments),
    )
