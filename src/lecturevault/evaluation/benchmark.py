from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
from typing import Iterable

from lecturevault.db.models import BenchmarkSample, GoldReferenceVersion, TranscriptSegment
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.transcript.canonical import CanonicalTranscriptMaterializer
from lecturevault.evaluation.metrics import (
    METRICS_VERSION,
    NORMALIZATION_VERSION,
    ERROR_ALIGNMENT_VERSION,
    ERROR_TAXONOMY_VERSION,
    ErrorEvent,
    classify_word_error,
    normalize_words,
    spans_overlap,
    technical_error_events,
    technical_term_metrics,
    text_error_metrics,
    word_error_alignment,
    word_tokens,
)


BENCHMARK_VERSION = "stage76-benchmark-v1"
GOLD_REFERENCE_SCHEMA = "stage76-gold-reference-v1"
EVALUATION_REPORT_SCHEMA = "stage76-evaluation-report-v1"
ERROR_ANALYSIS_VERSION = "stage761-error-analysis-v1"
ERROR_ANALYSIS_SCHEMA = "stage761-error-analysis-v1"


class BenchmarkIntegrityError(RuntimeError):
    """Raised when immutable benchmark provenance or artifacts no longer match."""


@dataclass(frozen=True)
class BenchmarkSampleResult:
    sample: BenchmarkSample
    segment_id: str
    start_sec: float
    end_sec: float
    reused: bool


@dataclass(frozen=True)
class GoldReferenceResult:
    lecture_id: str
    sample_id: str
    sample_pk: str
    gold_reference_pk: str
    version_number: int
    artifact_path: str
    text_path: str
    sha256: str
    text_sha256: str
    technical_terms: tuple[str, ...]
    annotator: str | None
    reused: bool

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["technical_terms"] = list(self.technical_terms)
        payload["human_verified_reference"] = True
        return payload


@dataclass(frozen=True)
class ErrorAnalysisResult:
    lecture_id: str
    sample_id: str
    sample_pk: str
    sample_kind: str
    segment_id: str
    gold_reference_pk: str
    gold_reference_version: int
    canonical_pk: str
    canonical_version_number: int
    analysis_version: str
    alignment_version: str
    taxonomy_version: str
    raw_error_count: int
    canonical_error_count: int
    fixed_error_count: int
    remaining_error_count: int
    introduced_error_count: int
    raw_errors: tuple[dict, ...]
    canonical_errors: tuple[dict, ...]
    raw_edit_counts: dict[str, int]
    canonical_edit_counts: dict[str, int]
    raw_taxonomy_counts: dict[str, int]
    canonical_taxonomy_counts: dict[str, int]

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["schema_version"] = ERROR_ANALYSIS_SCHEMA
        payload["gold_reference_human_verified"] = True
        payload["raw_errors"] = list(self.raw_errors)
        payload["canonical_errors"] = list(self.canonical_errors)
        return payload


@dataclass(frozen=True)
class EvaluationResult:
    lecture_id: str
    evaluation_run_pk: str
    canonical_pk: str
    canonical_version_number: int
    detector_version: str
    metrics_version: str
    benchmark_set_hash: str
    sample_count: int
    missing_gold_reference_count: int
    report_path: str
    sha256: str
    reused: bool
    summary: dict

    def to_dict(self) -> dict:
        return asdict(self)


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_bytes(payload: object) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _normalized_reference_text(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _technical_terms(values: Iterable[str]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = " ".join(value.strip().split())
        key = normalize_words(cleaned)
        if cleaned and key and key not in seen:
            seen.add(key)
            result.append(cleaned)
    return tuple(result)


def segment_snapshot_hash(segment: TranscriptSegment) -> str:
    payload = {
        "segment_pk": segment.segment_pk,
        "segment_id": segment.segment_id,
        "start_sec": float(segment.start_sec),
        "end_sec": float(segment.end_sec),
        "language": segment.language,
        "text": segment.text,
    }
    return _sha256_bytes(_json_bytes(payload))


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _find_segment(repository: LectureVaultRepository, *, lecture_pk: str, segment_id: str) -> TranscriptSegment:
    for segment in repository.list_transcript_segments(lecture_pk=lecture_pk, transcript_level="RAW"):
        if segment.segment_id == segment_id:
            return segment
    raise KeyError(f"RAW transcript segment not found: {segment_id}")


def _current_ambiguities(repository: LectureVaultRepository, *, lecture_pk: str, segment_pk: str, detector_version: str):
    return [
        item for item in repository.list_transcript_ambiguities(lecture_pk)
        if item.segment_pk == segment_pk and item.detector_version == detector_version
    ]


def _greedy_matches(ambiguities, events: list[ErrorEvent]) -> tuple[dict[str, int], set[int]]:
    matched_events: set[int] = set()
    mapping: dict[str, int] = {}
    for ambiguity in sorted(ambiguities, key=lambda item: (item.raw_start_char, item.raw_end_char, item.ambiguity_pk)):
        for idx, event in enumerate(events):
            if idx in matched_events:
                continue
            if spans_overlap(ambiguity.raw_start_char, ambiguity.raw_end_char, event):
                mapping[ambiguity.ambiguity_pk] = idx
                matched_events.add(idx)
                break
    return mapping, matched_events


def _target_match(text: str | None, event: ErrorEvent) -> bool:
    if not text:
        return False
    normalized = normalize_words(text)
    return normalized in set(event.target_terms)


class BenchmarkService:
    """Stage 7.6 selected-sample benchmark registry and human Gold Reference store."""

    def __init__(self, *, repository: LectureVaultRepository, gold_root: str | Path):
        self.repository = repository
        self.gold_root = Path(gold_root).expanduser().resolve()

    def add_sample(
        self,
        *,
        lecture_id: str,
        segment_id: str,
        sample_kind: str,
        sample_id: str | None = None,
        notes: str | None = None,
    ) -> BenchmarkSampleResult:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        segment = _find_segment(self.repository, lecture_pk=lecture.lecture_pk, segment_id=segment_id)
        resolved_sample_id = (sample_id or f"{lecture_id}-{segment_id}").strip()
        sample, reused = self.repository.create_benchmark_sample(
            lecture_pk=lecture.lecture_pk,
            segment_pk=segment.segment_pk,
            sample_id=resolved_sample_id,
            sample_kind=sample_kind,
            raw_snapshot_hash=segment_snapshot_hash(segment),
            notes=notes,
        )
        return BenchmarkSampleResult(sample, segment.segment_id, segment.start_sec, segment.end_sec, reused)

    def _segment_for_sample(self, sample: BenchmarkSample) -> TranscriptSegment:
        segments = self.repository.list_transcript_segments(lecture_pk=sample.lecture_pk, transcript_level="RAW")
        for segment in segments:
            if segment.segment_pk == sample.segment_pk:
                actual = segment_snapshot_hash(segment)
                if actual != sample.raw_snapshot_hash:
                    raise BenchmarkIntegrityError(
                        f"Immutable RAW benchmark snapshot changed for sample {sample.sample_id}"
                    )
                return segment
        raise BenchmarkIntegrityError(f"RAW segment missing for benchmark sample {sample.sample_id}")

    def export_reference_template(self, *, sample_pk: str, output_path: str | Path) -> Path:
        sample = self.repository.get_benchmark_sample(sample_pk)
        if sample is None:
            raise KeyError(f"Benchmark sample not found: {sample_pk}")
        segment = self._segment_for_sample(sample)
        path = Path(output_path).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(segment.text.strip())
            handle.write("\n")
        return path

    def _validate_gold_artifact(self, item: GoldReferenceVersion) -> dict:
        path = Path(item.artifact_path)
        if not path.is_file():
            raise BenchmarkIntegrityError(f"Gold Reference artifact missing: {path}")
        if _sha256_file(path) != item.sha256:
            raise BenchmarkIntegrityError(f"Gold Reference artifact SHA-256 mismatch: {path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise BenchmarkIntegrityError(f"Invalid Gold Reference JSON: {path}") from exc
        if payload.get("schema_version") != GOLD_REFERENCE_SCHEMA:
            raise BenchmarkIntegrityError(f"Unsupported Gold Reference schema: {path}")
        if payload.get("human_verified_reference") is not True:
            raise BenchmarkIntegrityError(f"Gold Reference is not marked human-verified: {path}")
        text_path = path.with_name(str(payload.get("text_artifact_file", "gold_reference.txt")))
        if not text_path.is_file():
            raise BenchmarkIntegrityError(f"Gold Reference text artifact missing: {text_path}")
        if _sha256_file(text_path) != item.text_sha256:
            raise BenchmarkIntegrityError(f"Gold Reference text SHA-256 mismatch: {text_path}")
        if _normalized_reference_text(text_path.read_text(encoding="utf-8")) != payload.get("text"):
            raise BenchmarkIntegrityError(f"Gold Reference JSON/text content mismatch: {path}")
        return payload

    def set_gold_reference(
        self,
        *,
        sample_pk: str,
        reference_file: str | Path,
        technical_terms: Iterable[str] = (),
        annotator: str | None = None,
        notes: str | None = None,
        human_verified: bool = False,
    ) -> GoldReferenceResult:
        if not human_verified:
            raise ValueError(
                "Gold Reference requires explicit --human-verified confirmation after listening to the selected audio sample"
            )
        sample = self.repository.get_benchmark_sample(sample_pk)
        if sample is None:
            raise KeyError(f"Benchmark sample not found: {sample_pk}")
        segment = self._segment_for_sample(sample)
        lecture = self.repository.get_lecture_by_pk(sample.lecture_pk)
        if lecture is None:
            raise BenchmarkIntegrityError(f"Lecture missing for sample {sample.sample_id}")
        ref_path = Path(reference_file).expanduser().resolve()
        if not ref_path.is_file():
            raise FileNotFoundError(f"Gold Reference text file not found: {ref_path}")
        reference_text = _normalized_reference_text(ref_path.read_text(encoding="utf-8"))
        if not reference_text:
            raise ValueError("Gold Reference text is empty")
        terms = _technical_terms(technical_terms)
        terms_json = json.dumps(list(terms), ensure_ascii=False, separators=(",", ":"))
        text_bytes = (reference_text + "\n").encode("utf-8")
        text_sha = _sha256_bytes(text_bytes)

        for existing in self.repository.list_gold_reference_versions(sample.sample_pk):
            if (
                existing.source_raw_snapshot_hash == sample.raw_snapshot_hash
                and existing.text_sha256 == text_sha
                and existing.technical_terms_json == terms_json
            ):
                payload = self._validate_gold_artifact(existing)
                return GoldReferenceResult(
                    lecture_id=lecture.lecture_id,
                    sample_id=sample.sample_id,
                    sample_pk=sample.sample_pk,
                    gold_reference_pk=existing.gold_reference_pk,
                    version_number=existing.version_number,
                    artifact_path=existing.artifact_path,
                    text_path=str(Path(existing.artifact_path).with_name(payload["text_artifact_file"])),
                    sha256=existing.sha256,
                    text_sha256=existing.text_sha256,
                    technical_terms=terms,
                    annotator=existing.annotator,
                    reused=True,
                )

        versions = self.repository.list_gold_reference_versions(sample.sample_pk)
        version_number = max((item.version_number for item in versions), default=0) + 1
        out_dir = self.gold_root / lecture.lecture_id / sample.sample_id / f"gold_v{version_number:04d}"
        if out_dir.exists():
            raise BenchmarkIntegrityError(f"Gold Reference version path already exists: {out_dir}")
        out_dir.mkdir(parents=True, exist_ok=False)
        text_path = out_dir / "gold_reference.txt"
        artifact_path = out_dir / "gold_reference.json"
        text_path.write_bytes(text_bytes)
        payload = {
            "schema_version": GOLD_REFERENCE_SCHEMA,
            "benchmark_version": BENCHMARK_VERSION,
            "human_verified_reference": True,
            "scope": "RAW_SEGMENT",
            "lecture_id": lecture.lecture_id,
            "lecture_pk": lecture.lecture_pk,
            "sample_id": sample.sample_id,
            "sample_pk": sample.sample_pk,
            "sample_kind": sample.sample_kind,
            "segment_id": segment.segment_id,
            "segment_pk": segment.segment_pk,
            "start_sec": segment.start_sec,
            "end_sec": segment.end_sec,
            "source_raw_snapshot_hash": sample.raw_snapshot_hash,
            "version_number": version_number,
            "annotator": annotator.strip() if annotator is not None and annotator.strip() else None,
            "notes": notes.strip() if notes is not None and notes.strip() else None,
            "technical_terms": list(terms),
            "normalization_version": NORMALIZATION_VERSION,
            "text_artifact_file": text_path.name,
            "text_sha256": text_sha,
            "text": reference_text,
        }
        artifact_bytes = _json_bytes(payload)
        artifact_path.write_bytes(artifact_bytes)
        artifact_sha = _sha256_bytes(artifact_bytes)
        created, reused = self.repository.create_gold_reference_version(
            sample_pk=sample.sample_pk,
            source_raw_snapshot_hash=sample.raw_snapshot_hash,
            artifact_path=artifact_path,
            sha256=artifact_sha,
            text_sha256=text_sha,
            technical_terms_json=terms_json,
            annotator=annotator,
            notes=notes,
        )
        if reused:
            # Local single-writer use should never race, but do not keep duplicate bytes if it does.
            for path in (artifact_path, text_path):
                path.unlink(missing_ok=True)
            out_dir.rmdir()
            payload = self._validate_gold_artifact(created)
            return GoldReferenceResult(
                lecture_id=lecture.lecture_id,
                sample_id=sample.sample_id,
                sample_pk=sample.sample_pk,
                gold_reference_pk=created.gold_reference_pk,
                version_number=created.version_number,
                artifact_path=created.artifact_path,
                text_path=str(Path(created.artifact_path).with_name(payload["text_artifact_file"])),
                sha256=created.sha256,
                text_sha256=created.text_sha256,
                technical_terms=terms,
                annotator=created.annotator,
                reused=True,
            )
        return GoldReferenceResult(
            lecture_id=lecture.lecture_id,
            sample_id=sample.sample_id,
            sample_pk=sample.sample_pk,
            gold_reference_pk=created.gold_reference_pk,
            version_number=created.version_number,
            artifact_path=created.artifact_path,
            text_path=str(text_path),
            sha256=created.sha256,
            text_sha256=created.text_sha256,
            technical_terms=terms,
            annotator=created.annotator,
            reused=False,
        )


def _error_context(text: str, *, token_index: int | None, boundary_index: int, context_words: int) -> str:
    tokens = word_tokens(text)
    if not tokens:
        return ""
    if token_index is None:
        center = max(0, min(boundary_index, len(tokens) - 1))
    else:
        center = max(0, min(token_index, len(tokens) - 1))
    start = max(0, center - context_words)
    end = min(len(tokens), center + context_words + 1)
    return text[tokens[start].start:tokens[end - 1].end]


def _error_anchor(item: dict) -> tuple:
    # Reference anchors make before/after comparisons stable even when the wrong
    # hypothesis token changes. Insertions are anchored to a reference boundary.
    if item["edit_type"] == "INSERTION":
        return ("INSERTION", int(item["reference_boundary_index"]))
    return (
        "REFERENCE",
        int(item["reference_boundary_index"]),
        str(item["normalized_reference"]),
    )


def _alignment_rows(
    *,
    reference_text: str,
    hypothesis_text: str,
    technical_terms: Iterable[str],
    context_words: int,
) -> list[dict]:
    rows: list[dict] = []
    for index, error in enumerate(word_error_alignment(reference_text, hypothesis_text), start=1):
        taxonomy = classify_word_error(
            error,
            reference_text=reference_text,
            hypothesis_text=hypothesis_text,
            technical_terms=technical_terms,
        )
        rows.append(
            {
                "error_index": index,
                "edit_type": error.edit_type,
                "taxonomy": taxonomy.label,
                "taxonomy_reason": taxonomy.reason,
                "reference_token_index": error.reference_token_index,
                "hypothesis_token_index": error.hypothesis_token_index,
                "reference_boundary_index": error.reference_boundary_index,
                "hypothesis_boundary_index": error.hypothesis_boundary_index,
                "reference_text": error.reference_text,
                "hypothesis_text": error.hypothesis_text,
                "normalized_reference": error.normalized_reference,
                "normalized_hypothesis": error.normalized_hypothesis,
                "reference_start_char": error.reference_start_char,
                "reference_end_char": error.reference_end_char,
                "hypothesis_start_char": error.hypothesis_start_char,
                "hypothesis_end_char": error.hypothesis_end_char,
                "reference_context": _error_context(
                    reference_text,
                    token_index=error.reference_token_index,
                    boundary_index=error.reference_boundary_index,
                    context_words=context_words,
                ),
                "hypothesis_context": _error_context(
                    hypothesis_text,
                    token_index=error.hypothesis_token_index,
                    boundary_index=error.hypothesis_boundary_index,
                    context_words=context_words,
                ),
            }
        )
    return rows


def _taxonomy_counts(rows: Iterable[dict]) -> dict[str, int]:
    result: dict[str, int] = {}
    for row in rows:
        key = str(row["taxonomy"])
        result[key] = result.get(key, 0) + 1
    return dict(sorted(result.items()))


def _edit_counts(rows: Iterable[dict]) -> dict[str, int]:
    result = {"SUBSTITUTION": 0, "INSERTION": 0, "DELETION": 0}
    for row in rows:
        key = str(row["edit_type"])
        result[key] = result.get(key, 0) + 1
    return result


class BenchmarkEvaluator:
    def __init__(
        self,
        *,
        repository: LectureVaultRepository,
        benchmark_service: BenchmarkService,
        canonical_materializer: CanonicalTranscriptMaterializer,
        detector_version: str,
        report_root: str | Path,
    ):
        self.repository = repository
        self.benchmark_service = benchmark_service
        self.canonical_materializer = canonical_materializer
        self.detector_version = detector_version
        self.report_root = Path(report_root).expanduser().resolve()

    @staticmethod
    def _canonical_segments(canonical_result) -> dict[str, dict]:
        artifact = Path(canonical_result.artifact_path)
        if not artifact.is_file() or _sha256_file(artifact) != canonical_result.sha256:
            raise BenchmarkIntegrityError(f"Canonical Transcript integrity check failed: {artifact}")
        payload = json.loads(artifact.read_text(encoding="utf-8"))
        result: dict[str, dict] = {}
        for segment in payload.get("segments", []):
            segment_id = str(segment.get("segment_id", ""))
            if not segment_id:
                continue
            text = segment.get("canonical_text")
            if text is None:
                text = segment.get("golden_text")
            if text is None:
                raise BenchmarkIntegrityError(f"Canonical artifact segment lacks canonical text: {segment_id}")
            copied = dict(segment)
            copied["canonical_text"] = str(text)
            result[segment_id] = copied
        return result

    def _sample_report(self, *, sample: BenchmarkSample, gold: GoldReferenceVersion, canonical_segments: dict[str, dict]) -> dict:
        segment = self.benchmark_service._segment_for_sample(sample)
        gold_payload = self.benchmark_service._validate_gold_artifact(gold)
        reference = str(gold_payload["text"])
        terms = tuple(str(item) for item in gold_payload.get("technical_terms", []))
        canonical_segment = canonical_segments.get(segment.segment_id)
        if canonical_segment is None:
            raise BenchmarkIntegrityError(
                f"Canonical Transcript does not contain benchmark segment {segment.segment_id}"
            )
        raw_text = segment.text
        canonical_text = str(canonical_segment["canonical_text"])
        raw_error = text_error_metrics(reference, raw_text)
        canonical_error = text_error_metrics(reference, canonical_text)
        raw_terms = technical_term_metrics(reference, raw_text, terms)
        canonical_terms = technical_term_metrics(reference, canonical_text, terms)
        technical_evaluable = bool(terms)
        expected_events = technical_error_events(raw_text, reference, terms) if technical_evaluable else []
        ambiguities = _current_ambiguities(
            self.repository,
            lecture_pk=sample.lecture_pk,
            segment_pk=segment.segment_pk,
            detector_version=self.detector_version,
        )
        ambiguity_matches, matched_events = _greedy_matches(ambiguities, expected_events)

        top1_hits = 0
        top3_hits = 0
        for ambiguity in ambiguities:
            event_idx = ambiguity_matches.get(ambiguity.ambiguity_pk)
            if event_idx is None:
                continue
            targets = set(expected_events[event_idx].target_terms)
            candidates = self.repository.list_ambiguity_candidates(ambiguity.ambiguity_pk)
            normalized = [normalize_words(item.candidate_text) for item in candidates]
            if normalized and normalized[0] in targets:
                top1_hits += 1
            if any(item in targets for item in normalized[:3]):
                top3_hits += 1

        auto_total = auto_correct = unsupported_auto = 0
        applied_total = applied_correct = 0
        applied_pks = set(str(item) for item in canonical_segment.get("applied_resolution_pks", []))
        for ambiguity in ambiguities:
            current = self.repository.get_current_ambiguity_resolution(ambiguity.ambiguity_pk)
            if current is None:
                continue
            event_idx = ambiguity_matches.get(ambiguity.ambiguity_pk)
            event = expected_events[event_idx] if event_idx is not None else None
            if current.resolution_status == "AUTO_RESOLVED":
                auto_total += 1
                if event is None:
                    unsupported_auto += 1
                elif _target_match(current.resolved_text, event):
                    auto_correct += 1
            if current.resolution_pk in applied_pks:
                applied_total += 1
                if event is not None and _target_match(current.resolved_text, event):
                    applied_correct += 1

        expected_count = len(expected_events)
        predicted_count = len(ambiguities)
        detection_tp = len(matched_events)
        sample_report = {
            "sample_id": sample.sample_id,
            "sample_pk": sample.sample_pk,
            "sample_kind": sample.sample_kind,
            "segment_id": segment.segment_id,
            "segment_pk": segment.segment_pk,
            "start_sec": segment.start_sec,
            "end_sec": segment.end_sec,
            "gold_reference_pk": gold.gold_reference_pk,
            "gold_reference_version": gold.version_number,
            "technical_terms": list(terms),
            "raw_snapshot_hash": sample.raw_snapshot_hash,
            "metrics": {
                "raw": {
                    "word_errors": raw_error.word_errors,
                    "reference_words": raw_error.reference_words,
                    "wer": raw_error.wer,
                    "char_errors": raw_error.char_errors,
                    "reference_chars": raw_error.reference_chars,
                    "cer": raw_error.cer,
                    "technical_term_reference_occurrences": raw_terms.reference_occurrences,
                    "technical_term_hypothesis_occurrences": raw_terms.hypothesis_occurrences,
                    "technical_term_matched_occurrences": raw_terms.matched_occurrences,
                    "technical_term_recall": raw_terms.recall,
                    "technical_term_precision": raw_terms.precision,
                    "technical_term_error_rate": raw_terms.error_rate,
                },
                "canonical": {
                    "word_errors": canonical_error.word_errors,
                    "reference_words": canonical_error.reference_words,
                    "wer": canonical_error.wer,
                    "char_errors": canonical_error.char_errors,
                    "reference_chars": canonical_error.reference_chars,
                    "cer": canonical_error.cer,
                    "technical_term_reference_occurrences": canonical_terms.reference_occurrences,
                    "technical_term_hypothesis_occurrences": canonical_terms.hypothesis_occurrences,
                    "technical_term_matched_occurrences": canonical_terms.matched_occurrences,
                    "technical_term_recall": canonical_terms.recall,
                    "technical_term_precision": canonical_terms.precision,
                    "technical_term_error_rate": canonical_terms.error_rate,
                },
                "stage7": {
                    "technical_labels_present": technical_evaluable,
                    "expected_technical_error_count": expected_count,
                    "predicted_ambiguity_count": predicted_count,
                    "detection_true_positive_count": detection_tp,
                    "detection_precision": _ratio(detection_tp, predicted_count) if technical_evaluable else None,
                    "detection_recall": _ratio(detection_tp, expected_count) if technical_evaluable else None,
                    "candidate_top1_hit_count": top1_hits,
                    "candidate_top3_hit_count": top3_hits,
                    "candidate_top1_recall": _ratio(top1_hits, expected_count) if technical_evaluable else None,
                    "candidate_top3_recall": _ratio(top3_hits, expected_count) if technical_evaluable else None,
                    "auto_resolution_count": auto_total,
                    "auto_resolution_correct_count": auto_correct,
                    "auto_resolution_precision": _ratio(auto_correct, auto_total) if technical_evaluable else None,
                    "unsupported_auto_resolution_count": unsupported_auto,
                    "unsupported_auto_resolution_rate": ((unsupported_auto / auto_total) if auto_total else 0.0) if technical_evaluable else None,
                    "applied_resolution_count": applied_total,
                    "applied_resolution_correct_count": applied_correct,
                    "correction_coverage": _ratio(applied_correct, expected_count) if technical_evaluable else None,
                    "erroneous_correction_rate": (((applied_total - applied_correct) / applied_total) if applied_total else 0.0) if technical_evaluable else None,
                },
                "improvement": {
                    "wer_delta_raw_minus_canonical": raw_error.wer - canonical_error.wer,
                    "cer_delta_raw_minus_canonical": raw_error.cer - canonical_error.cer,
                    "technical_term_recall_delta": (
                        None
                        if raw_terms.recall is None or canonical_terms.recall is None
                        else canonical_terms.recall - raw_terms.recall
                    ),
                },
            },
        }
        return sample_report

    @staticmethod
    def _summary(sample_reports: list[dict]) -> dict:
        raw_word_errors = sum(item["metrics"]["raw"]["word_errors"] for item in sample_reports)
        ref_words = sum(item["metrics"]["raw"]["reference_words"] for item in sample_reports)
        can_word_errors = sum(item["metrics"]["canonical"]["word_errors"] for item in sample_reports)
        raw_char_errors = sum(item["metrics"]["raw"]["char_errors"] for item in sample_reports)
        ref_chars = sum(item["metrics"]["raw"]["reference_chars"] for item in sample_reports)
        can_char_errors = sum(item["metrics"]["canonical"]["char_errors"] for item in sample_reports)
        ref_terms = sum(item["metrics"]["raw"]["technical_term_reference_occurrences"] for item in sample_reports)
        raw_matched_terms = sum(item["metrics"]["raw"]["technical_term_matched_occurrences"] for item in sample_reports)
        raw_hyp_terms = sum(item["metrics"]["raw"]["technical_term_hypothesis_occurrences"] for item in sample_reports)
        can_matched_terms = sum(item["metrics"]["canonical"]["technical_term_matched_occurrences"] for item in sample_reports)
        can_hyp_terms = sum(item["metrics"]["canonical"]["technical_term_hypothesis_occurrences"] for item in sample_reports)
        stage7_reports = [item for item in sample_reports if item["metrics"]["stage7"]["technical_labels_present"]]
        expected = sum(item["metrics"]["stage7"]["expected_technical_error_count"] for item in stage7_reports)
        predicted = sum(item["metrics"]["stage7"]["predicted_ambiguity_count"] for item in stage7_reports)
        detection_tp = sum(item["metrics"]["stage7"]["detection_true_positive_count"] for item in stage7_reports)
        top1 = sum(item["metrics"]["stage7"]["candidate_top1_hit_count"] for item in stage7_reports)
        top3 = sum(item["metrics"]["stage7"]["candidate_top3_hit_count"] for item in stage7_reports)
        auto_total = sum(item["metrics"]["stage7"]["auto_resolution_count"] for item in stage7_reports)
        auto_correct = sum(item["metrics"]["stage7"]["auto_resolution_correct_count"] for item in stage7_reports)
        unsupported = sum(item["metrics"]["stage7"]["unsupported_auto_resolution_count"] for item in stage7_reports)
        applied = sum(item["metrics"]["stage7"]["applied_resolution_count"] for item in stage7_reports)
        applied_correct = sum(item["metrics"]["stage7"]["applied_resolution_correct_count"] for item in stage7_reports)
        raw_wer = raw_word_errors / ref_words if ref_words else 0.0
        canonical_wer = can_word_errors / ref_words if ref_words else 0.0
        raw_cer = raw_char_errors / ref_chars if ref_chars else 0.0
        canonical_cer = can_char_errors / ref_chars if ref_chars else 0.0
        raw_term_recall = _ratio(raw_matched_terms, ref_terms)
        canonical_term_recall = _ratio(can_matched_terms, ref_terms)
        return {
            "sample_count": len(sample_reports),
            "raw": {
                "wer": raw_wer,
                "cer": raw_cer,
                "word_errors": raw_word_errors,
                "reference_words": ref_words,
                "char_errors": raw_char_errors,
                "reference_chars": ref_chars,
                "technical_term_reference_occurrences": ref_terms,
                "technical_term_hypothesis_occurrences": raw_hyp_terms,
                "technical_term_matched_occurrences": raw_matched_terms,
                "technical_term_recall": raw_term_recall,
                "technical_term_precision": _ratio(raw_matched_terms, raw_hyp_terms),
                "technical_term_error_rate": None if raw_term_recall is None else 1.0 - raw_term_recall,
            },
            "canonical": {
                "wer": canonical_wer,
                "cer": canonical_cer,
                "word_errors": can_word_errors,
                "reference_words": ref_words,
                "char_errors": can_char_errors,
                "reference_chars": ref_chars,
                "technical_term_reference_occurrences": ref_terms,
                "technical_term_hypothesis_occurrences": can_hyp_terms,
                "technical_term_matched_occurrences": can_matched_terms,
                "technical_term_recall": canonical_term_recall,
                "technical_term_precision": _ratio(can_matched_terms, can_hyp_terms),
                "technical_term_error_rate": None if canonical_term_recall is None else 1.0 - canonical_term_recall,
            },
            "stage7": {
                "technical_evaluable_sample_count": len(stage7_reports),
                "expected_technical_error_count": expected,
                "predicted_ambiguity_count": predicted,
                "detection_true_positive_count": detection_tp,
                "detection_precision": _ratio(detection_tp, predicted) if stage7_reports else None,
                "detection_recall": _ratio(detection_tp, expected) if stage7_reports else None,
                "candidate_top1_recall": _ratio(top1, expected) if stage7_reports else None,
                "candidate_top3_recall": _ratio(top3, expected) if stage7_reports else None,
                "auto_resolution_count": auto_total,
                "auto_resolution_precision": _ratio(auto_correct, auto_total) if stage7_reports else None,
                "unsupported_auto_resolution_rate": ((unsupported / auto_total) if auto_total else 0.0) if stage7_reports else None,
                "correction_coverage": _ratio(applied_correct, expected) if stage7_reports else None,
                "erroneous_correction_rate": (((applied - applied_correct) / applied) if applied else 0.0) if stage7_reports else None,
            },
            "improvement": {
                "wer_delta_raw_minus_canonical": raw_wer - canonical_wer,
                "cer_delta_raw_minus_canonical": raw_cer - canonical_cer,
                "technical_term_recall_delta": (
                    None
                    if raw_term_recall is None or canonical_term_recall is None
                    else canonical_term_recall - raw_term_recall
                ),
            },
        }

    def analyze_errors(
        self,
        *,
        lecture_id: str,
        sample_id: str,
        context_words: int = 4,
    ) -> ErrorAnalysisResult:
        if context_words < 0 or context_words > 20:
            raise ValueError("context_words must be between 0 and 20")
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        matches = [item for item in self.repository.list_benchmark_samples(lecture.lecture_pk) if item.sample_id == sample_id]
        if not matches:
            raise KeyError(f"Benchmark sample not found for {lecture_id}: {sample_id}")
        if len(matches) != 1:
            raise BenchmarkIntegrityError(f"Duplicate benchmark sample_id for {lecture_id}: {sample_id}")
        sample = matches[0]
        gold = self.repository.get_latest_gold_reference_version(sample.sample_pk)
        if gold is None:
            raise ValueError(f"No human-verified Gold Reference exists for sample {sample_id}")
        segment = self.benchmark_service._segment_for_sample(sample)
        gold_payload = self.benchmark_service._validate_gold_artifact(gold)
        reference_text = str(gold_payload["text"])
        technical_terms = tuple(str(item) for item in gold_payload.get("technical_terms", []))

        canonical = self.canonical_materializer.materialize(lecture_id=lecture_id)
        canonical_segments = self._canonical_segments(canonical)
        canonical_segment = canonical_segments.get(segment.segment_id)
        if canonical_segment is None:
            raise BenchmarkIntegrityError(
                f"Canonical Transcript does not contain benchmark segment {segment.segment_id}"
            )
        raw_text = segment.text
        canonical_text = str(canonical_segment["canonical_text"])
        raw_rows = _alignment_rows(
            reference_text=reference_text,
            hypothesis_text=raw_text,
            technical_terms=technical_terms,
            context_words=context_words,
        )
        canonical_rows = _alignment_rows(
            reference_text=reference_text,
            hypothesis_text=canonical_text,
            technical_terms=technical_terms,
            context_words=context_words,
        )

        raw_anchors = Counter(_error_anchor(item) for item in raw_rows)
        canonical_anchors = Counter(_error_anchor(item) for item in canonical_rows)
        fixed = raw_anchors - canonical_anchors
        introduced = canonical_anchors - raw_anchors
        remaining = raw_anchors & canonical_anchors

        # Add compact summaries without changing the immutable Stage 7.6 report.
        for rows in (raw_rows, canonical_rows):
            for row in rows:
                row["alignment_version"] = ERROR_ALIGNMENT_VERSION
                row["taxonomy_version"] = ERROR_TAXONOMY_VERSION

        result = ErrorAnalysisResult(
            lecture_id=lecture_id,
            sample_id=sample.sample_id,
            sample_pk=sample.sample_pk,
            sample_kind=sample.sample_kind,
            segment_id=segment.segment_id,
            gold_reference_pk=gold.gold_reference_pk,
            gold_reference_version=gold.version_number,
            canonical_pk=canonical.canonical_pk,
            canonical_version_number=canonical.version_number,
            analysis_version=ERROR_ANALYSIS_VERSION,
            alignment_version=ERROR_ALIGNMENT_VERSION,
            taxonomy_version=ERROR_TAXONOMY_VERSION,
            raw_error_count=len(raw_rows),
            canonical_error_count=len(canonical_rows),
            fixed_error_count=sum(fixed.values()),
            remaining_error_count=sum(remaining.values()),
            introduced_error_count=sum(introduced.values()),
            raw_errors=tuple(raw_rows),
            canonical_errors=tuple(canonical_rows),
            raw_edit_counts=_edit_counts(raw_rows),
            canonical_edit_counts=_edit_counts(canonical_rows),
            raw_taxonomy_counts=_taxonomy_counts(raw_rows),
            canonical_taxonomy_counts=_taxonomy_counts(canonical_rows),
        )
        return result

    def evaluate(self, *, lecture_id: str) -> EvaluationResult:
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        samples = self.repository.list_benchmark_samples(lecture.lecture_pk)
        if not samples:
            raise ValueError(f"No Stage 7.6 benchmark samples registered for lecture {lecture_id}")
        canonical = self.canonical_materializer.materialize(lecture_id=lecture_id)
        canonical_segments = self._canonical_segments(canonical)

        selected: list[tuple[BenchmarkSample, GoldReferenceVersion]] = []
        missing = 0
        benchmark_identity: list[dict] = []
        for sample in samples:
            self.benchmark_service._segment_for_sample(sample)
            gold = self.repository.get_latest_gold_reference_version(sample.sample_pk)
            if gold is None:
                missing += 1
                continue
            self.benchmark_service._validate_gold_artifact(gold)
            selected.append((sample, gold))
            benchmark_identity.append(
                {
                    "sample_pk": sample.sample_pk,
                    "sample_id": sample.sample_id,
                    "raw_snapshot_hash": sample.raw_snapshot_hash,
                    "gold_reference_pk": gold.gold_reference_pk,
                    "gold_reference_version": gold.version_number,
                    "gold_reference_sha256": gold.sha256,
                    "technical_terms_json": gold.technical_terms_json,
                }
            )
        if not selected:
            raise ValueError(
                f"No human-verified Gold Reference exists for the registered samples of {lecture_id}"
            )
        benchmark_set_hash = _sha256_bytes(_json_bytes(sorted(benchmark_identity, key=lambda item: item["sample_id"])))
        sample_reports = [
            self._sample_report(sample=sample, gold=gold, canonical_segments=canonical_segments)
            for sample, gold in selected
        ]
        summary = self._summary(sample_reports)
        report_payload = {
            "schema_version": EVALUATION_REPORT_SCHEMA,
            "benchmark_version": BENCHMARK_VERSION,
            "metrics_version": METRICS_VERSION,
            "normalization_version": NORMALIZATION_VERSION,
            "lecture_id": lecture_id,
            "lecture_pk": lecture.lecture_pk,
            "detector_version": self.detector_version,
            "canonical_pk": canonical.canonical_pk,
            "canonical_version_number": canonical.version_number,
            "canonical_artifact_kind": canonical.artifact_kind,
            "canonical_sha256": canonical.sha256,
            "canonical_gold_reference": False,
            "benchmark_set_hash": benchmark_set_hash,
            "registered_sample_count": len(samples),
            "evaluated_sample_count": len(selected),
            "missing_gold_reference_count": missing,
            "summary": summary,
            "samples": sample_reports,
        }
        report_bytes = _json_bytes(report_payload)
        report_sha = _sha256_bytes(report_bytes)
        out_dir = self.report_root / lecture_id
        out_dir.mkdir(parents=True, exist_ok=True)
        report_path = out_dir / f"stage76_{benchmark_set_hash[:12]}_{canonical.sha256[:12]}.json"
        if report_path.exists():
            if _sha256_file(report_path) != report_sha:
                raise BenchmarkIntegrityError(f"Existing evaluation report has different bytes: {report_path}")
        else:
            report_path.write_bytes(report_bytes)
        run, reused = self.repository.create_benchmark_evaluation_run(
            lecture_pk=lecture.lecture_pk,
            canonical_pk=canonical.canonical_pk,
            detector_version=self.detector_version,
            metrics_version=METRICS_VERSION,
            benchmark_set_hash=benchmark_set_hash,
            sample_count=len(selected),
            report_path=report_path,
            sha256=report_sha,
        )
        return EvaluationResult(
            lecture_id=lecture_id,
            evaluation_run_pk=run.evaluation_run_pk,
            canonical_pk=canonical.canonical_pk,
            canonical_version_number=canonical.version_number,
            detector_version=self.detector_version,
            metrics_version=METRICS_VERSION,
            benchmark_set_hash=benchmark_set_hash,
            sample_count=len(selected),
            missing_gold_reference_count=missing,
            report_path=str(report_path),
            sha256=report_sha,
            reused=reused,
            summary=summary,
        )
