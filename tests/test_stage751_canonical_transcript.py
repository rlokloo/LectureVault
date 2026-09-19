from __future__ import annotations

from datetime import date
import json
from pathlib import Path

import pytest

from lecturevault.app import build_parser
from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.transcript.canonical import (
    CANONICAL_ARTIFACT_KIND,
    CANONICAL_ARTIFACT_SCHEMA,
    CANONICAL_PRODUCER_VERSION,
    LEGACY_CANONICAL_EQUIVALENT_KIND,
    CanonicalTranscriptMaterializer,
    classify_canonical_version,
)
from lecturevault.transcript.golden import (
    GOLDEN_ARTIFACT_SCHEMA,
    GOLDEN_PRODUCER_VERSION,
    GoldenTranscriptIntegrityError,
    GoldenTranscriptMaterializer,
)
from lecturevault.transcript.review import TranscriptReviewService


DETECTOR_VERSION = "stage722-detector-v3"
GENERATOR_VERSION = "stage722-candidates-v3:fixture"


def _course() -> CourseConfig:
    return CourseConfig(
        code="TSDA",
        slug="time_series_data_analysis",
        term="2026F",
        name_ko="시계열",
        name_en="Time Series",
        professor_id="N",
        lectures_per_week=2,
        default_duration_min=120,
        total_weeks=15,
        current_week=3,
    )


def _setup(tmp_path: Path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    cfg = _course()
    repo.ensure_course(cfg)
    lecture, _ = repo.create_lecture(
        course_code=cfg.code,
        term=cfg.term,
        lecture_sequence=1,
        lecture_date=date(2026, 9, 10),
    )
    segments = repo.replace_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
        segments=[
            {
                "segment_id": "C0001",
                "start_sec": 0.0,
                "end_sec": 30.0,
                "text": "We first review decomposition.",
                "language": "en",
            },
            {
                "segment_id": "C0002",
                "start_sec": 30.0,
                "end_sec": 60.0,
                "text": "Next we discuss order correlation and prediction internal carefully.",
                "language": "en",
            },
        ],
    )
    review = TranscriptReviewService(repository=repo, detector_version=DETECTOR_VERSION)
    legacy = GoldenTranscriptMaterializer(
        repository=repo,
        review_service=review,
        output_root=tmp_path / "data" / "transcripts" / "golden",
    )
    canonical = CanonicalTranscriptMaterializer(
        repository=repo,
        review_service=review,
        output_root=tmp_path / "data" / "transcripts" / "canonical",
        legacy_output_root=tmp_path / "data" / "transcripts" / "golden",
    )
    return repo, lecture, segments, review, legacy, canonical


def _ambiguity_candidate(repo, *, lecture_pk: str, segment, raw_text: str, candidate_text: str):
    start = segment.text.index(raw_text)
    ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture_pk,
        segment_pk=segment.segment_pk,
        raw_start_char=start,
        raw_end_char=start + len(raw_text),
        raw_text=raw_text,
        ambiguity_type="TECHNICAL_TERM",
        detection_method="DETERMINISTIC_FUZZY_TECHNICAL_TERM",
        detector_version=DETECTOR_VERSION,
        detection_score=0.99,
    )
    candidate = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text=candidate_text,
        candidate_source="PRIMARY_RESOURCE",
        generator_version=GENERATOR_VERSION,
        rank=1,
        lexical_score=0.95,
        context_score=1.0,
        final_score=0.99,
        eligible_for_auto_resolution=True,
    )
    return ambiguity, candidate


def _auto(repo, ambiguity, candidate):
    return repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        selected_candidate_pk=candidate.candidate_pk,
        resolved_text=candidate.candidate_text,
        resolution_status="AUTO_RESOLVED",
        resolution_method="LLM",
        resolver_version="stage73-resolver-v1:test",
        confidence=0.999,
        auto_resolution_eligible=True,
        reason="All precision-first gates passed.",
    )


def _unresolved(repo, ambiguity):
    return repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        resolution_status="UNRESOLVED",
        resolution_method="LLM",
        resolver_version="stage73-resolver-v1:test",
        confidence=0.99,
        reason="No safe resolution.",
    )


def _payload(result) -> dict:
    return json.loads(Path(result.artifact_path).read_text(encoding="utf-8"))


def test_stage751_schema_stays_v7_and_both_cli_names_exist():
    assert SCHEMA_VERSION == 15
    parser = build_parser()
    canonical = parser.parse_args(["materialize-canonical-transcript", "--lecture-id", "L01"])
    legacy = parser.parse_args(["materialize-golden-transcript", "--lecture-id", "L01"])
    listed = parser.parse_args(["list-canonical-transcripts", "--lecture-id", "L01"])
    assert canonical.lecture_id == "L01"
    assert legacy.lecture_id == "L01"
    assert listed.lecture_id == "L01"


def test_stage751_existing_stage75_same_snapshot_is_reused_without_copy_or_rename(tmp_path: Path):
    repo, lecture, _, _, legacy, canonical = _setup(tmp_path)
    old = legacy.materialize(lecture_id=lecture.lecture_id)
    old_json = Path(old.artifact_path).read_bytes()
    old_text = Path(old.text_path).read_bytes()

    result = canonical.materialize(lecture_id=lecture.lecture_id)
    assert result.version_number == 1
    assert result.canonical_pk == old.golden_pk
    assert result.reused is True
    assert result.legacy_source is True
    assert result.artifact_kind == LEGACY_CANONICAL_EQUIVALENT_KIND
    assert result.artifact_schema == GOLDEN_ARTIFACT_SCHEMA
    assert result.producer_version == GOLDEN_PRODUCER_VERSION
    assert result.canonical_equivalent is True
    assert Path(result.artifact_path).read_bytes() == old_json
    assert Path(result.text_path).read_bytes() == old_text
    assert not (tmp_path / "data" / "transcripts" / "canonical").exists()
    assert len(repo.list_golden_transcript_versions(lecture.lecture_pk)) == 1


def test_stage751_legacy_result_is_explicitly_not_a_gold_reference(tmp_path: Path):
    _, lecture, _, _, legacy, canonical = _setup(tmp_path)
    legacy.materialize(lecture_id=lecture.lecture_id)
    result = canonical.materialize(lecture_id=lecture.lecture_id)
    payload = result.to_dict()
    assert payload["gold_reference"] is False
    assert payload["legacy_source"] is True
    assert payload["canonical_equivalent"] is True
    assert payload["storage_backend"] == "golden_transcript_versions"


def test_stage751_new_snapshot_after_legacy_v1_creates_native_canonical_v2(tmp_path: Path):
    repo, lecture, segments, review, legacy, canonical = _setup(tmp_path)
    v1 = legacy.materialize(lecture_id=lecture.lecture_id)
    v1_json = Path(v1.artifact_path).read_bytes()
    v1_text = Path(v1.text_path).read_bytes()

    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    accepted = review.accept(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_pk=candidate.candidate_pk,
        reason="Verified single span.",
    ).resolution

    v2 = canonical.materialize(lecture_id=lecture.lecture_id)
    assert v2.version_number == 2
    assert v2.legacy_source is False
    assert v2.artifact_kind == CANONICAL_ARTIFACT_KIND
    assert v2.producer_version == CANONICAL_PRODUCER_VERSION
    assert v2.artifact_schema == CANONICAL_ARTIFACT_SCHEMA
    assert accepted.resolution_pk in v2.applied_resolution_pks
    assert Path(v2.artifact_path).name == "canonical_transcript.json"
    assert Path(v2.text_path).name == "canonical_transcript.txt"
    assert Path(v2.artifact_path).parent.name == "canonical_v0002"
    assert "transcripts/canonical" in Path(v2.artifact_path).as_posix()
    assert Path(v1.artifact_path).read_bytes() == v1_json
    assert Path(v1.text_path).read_bytes() == v1_text


def test_stage751_native_payload_calls_it_canonical_and_not_gold_reference(tmp_path: Path):
    repo, lecture, segments, _, _, canonical = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    _auto(repo, ambiguity, candidate)
    result = canonical.materialize(lecture_id=lecture.lecture_id)
    payload = _payload(result)

    assert payload["schema_version"] == CANONICAL_ARTIFACT_SCHEMA
    assert payload["artifact_kind"] == CANONICAL_ARTIFACT_KIND
    assert payload["purpose"] == "SYSTEM_CANONICAL_TRANSCRIPT"
    assert payload["gold_reference"] is False
    assert payload["human_verified_reference"] is False
    assert "canonical_text" in payload["segments"][1]
    assert "golden_text" not in payload["segments"][1]
    assert payload["text_artifact_file"] == "canonical_transcript.txt"


def test_stage751_auto_resolved_is_mandatorily_applied_to_native_canonical(tmp_path: Path):
    repo, lecture, segments, _, _, canonical = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    resolution = _auto(repo, ambiguity, candidate)
    result = canonical.materialize(lecture_id=lecture.lecture_id)
    payload = _payload(result)

    assert result.applied_resolution_count == 1
    assert result.applied_resolution_pks == (resolution.resolution_pk,)
    assert "autocorrelation" in payload["text"]
    assert "order correlation" not in payload["segments"][1]["canonical_text"]
    links = repo.list_golden_transcript_resolution_links(result.canonical_pk)
    assert len(links) == 1
    assert payload["text"][links[0].output_start_char:links[0].output_end_char] == "autocorrelation"


def test_stage751_manual_accepted_is_applied_but_no_full_human_transcript_is_required(tmp_path: Path):
    repo, lecture, segments, review, _, canonical = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="prediction internal",
        candidate_text="prediction interval",
    )
    accepted = review.accept(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_pk=candidate.candidate_pk,
        reason="Verified only this ambiguity span.",
    ).resolution
    result = canonical.materialize(lecture_id=lecture.lecture_id)
    payload = _payload(result)
    assert accepted.resolution_pk in result.applied_resolution_pks
    assert "prediction interval" in payload["text"]
    assert payload["human_verified_reference"] is False


def test_stage751_unresolved_preserves_raw_and_still_materializes_automatically(tmp_path: Path):
    repo, lecture, segments, _, _, canonical = _setup(tmp_path)
    ambiguity, _ = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    _unresolved(repo, ambiguity)
    result = canonical.materialize(lecture_id=lecture.lecture_id)
    payload = _payload(result)
    assert result.applied_resolution_count == 0
    assert result.pending_ambiguity_count == 1
    assert "order correlation" in payload["text"]
    assert payload["gold_reference"] is False


def test_stage751_same_native_snapshot_reuses_v1_exactly(tmp_path: Path):
    repo, lecture, segments, _, _, canonical = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    _auto(repo, ambiguity, candidate)
    first = canonical.materialize(lecture_id=lecture.lecture_id)
    first_json = Path(first.artifact_path).read_bytes()
    first_text = Path(first.text_path).read_bytes()

    second = canonical.materialize(lecture_id=lecture.lecture_id)
    assert second.reused is True
    assert second.canonical_pk == first.canonical_pk
    assert second.version_number == first.version_number == 1
    assert second.legacy_source is False
    assert Path(first.artifact_path).read_bytes() == first_json
    assert Path(first.text_path).read_bytes() == first_text
    assert len(repo.list_golden_transcript_versions(lecture.lecture_pk)) == 1


def test_stage751_native_tamper_is_hard_failure_not_regeneration(tmp_path: Path):
    repo, lecture, segments, _, _, canonical = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    _auto(repo, ambiguity, candidate)
    result = canonical.materialize(lecture_id=lecture.lecture_id)
    Path(result.artifact_path).write_text("{}\n", encoding="utf-8")
    with pytest.raises(GoldenTranscriptIntegrityError, match="Canonical artifact SHA-256 mismatch"):
        canonical.materialize(lecture_id=lecture.lecture_id)


def test_stage751_version_classification_distinguishes_legacy_and_native(tmp_path: Path):
    repo, lecture, segments, review, legacy, canonical = _setup(tmp_path)
    legacy.materialize(lecture_id=lecture.lecture_id)
    first = repo.list_golden_transcript_versions(lecture.lecture_pk)[0]
    assert classify_canonical_version(first) == (LEGACY_CANONICAL_EQUIVALENT_KIND, True)

    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    review.accept(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_pk=candidate.candidate_pk,
        reason="Verified.",
    )
    canonical.materialize(lecture_id=lecture.lecture_id)
    second = repo.list_golden_transcript_versions(lecture.lecture_pk)[1]
    assert classify_canonical_version(second) == (CANONICAL_ARTIFACT_KIND, False)
