from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path

import pytest

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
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
                "text": "We first review the decomposition example.",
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
    materializer = GoldenTranscriptMaterializer(
        repository=repo,
        review_service=review,
        output_root=tmp_path / "data" / "transcripts" / "golden",
    )
    return repo, lecture, segments, review, materializer


def _ambiguity_candidate(
    repo: LectureVaultRepository,
    *,
    lecture_pk: str,
    segment,
    raw_text: str,
    candidate_text: str,
    detector_version: str = DETECTOR_VERSION,
):
    start = segment.text.index(raw_text)
    ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture_pk,
        segment_pk=segment.segment_pk,
        raw_start_char=start,
        raw_end_char=start + len(raw_text),
        raw_text=raw_text,
        ambiguity_type="TECHNICAL_TERM",
        detection_method="DETERMINISTIC_FUZZY_TECHNICAL_TERM",
        detector_version=detector_version,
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


def test_stage75_zero_ambiguity_materializes_full_lecture_and_raw_equals_golden(tmp_path: Path):
    repo, lecture, segments, _, materializer = _setup(tmp_path)
    result = materializer.materialize(lecture_id=lecture.lecture_id)
    payload = _payload(result)

    expected = "\n".join(item.text for item in segments)
    assert result.version_number == 1
    assert result.reused is False
    assert result.applied_resolution_count == 0
    assert payload["schema_version"] == GOLDEN_ARTIFACT_SCHEMA
    assert payload["producer_version"] == GOLDEN_PRODUCER_VERSION
    assert payload["text"] == expected
    assert Path(result.text_path).read_text(encoding="utf-8") == expected
    assert payload["applied_resolution_pks"] == []
    assert repo.list_golden_transcript_resolution_links(result.golden_pk) == []


def test_stage75_auto_resolved_span_is_mandatorily_applied_and_linked(tmp_path: Path):
    repo, lecture, segments, _, materializer = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    resolution = _auto(repo, ambiguity, candidate)

    result = materializer.materialize(lecture_id=lecture.lecture_id)
    payload = _payload(result)
    assert result.applied_resolution_count == 1
    assert resolution.resolution_pk in result.applied_resolution_pks
    assert "autocorrelation" in payload["text"]
    assert "order correlation" not in payload["segments"][1]["golden_text"]

    links = repo.list_golden_transcript_resolution_links(result.golden_pk)
    assert len(links) == 1
    link = links[0]
    assert link.resolution_pk == resolution.resolution_pk
    assert link.output_start_char is not None and link.output_end_char is not None
    assert payload["text"][link.output_start_char:link.output_end_char] == "autocorrelation"


def test_stage75_all_auto_and_manual_accepted_spans_are_included_100_percent(tmp_path: Path):
    repo, lecture, segments, review, materializer = _setup(tmp_path)
    amb1, cand1 = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    amb2, cand2 = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="prediction internal",
        candidate_text="prediction interval",
    )
    auto = _auto(repo, amb1, cand1)
    manual = review.accept(
        ambiguity_pk=amb2.ambiguity_pk,
        candidate_pk=cand2.candidate_pk,
        reason="Verified by human review.",
    ).resolution

    result = materializer.materialize(lecture_id=lecture.lecture_id)
    payload = _payload(result)
    assert result.applied_resolution_count == 2
    assert set(result.applied_resolution_pks) == {auto.resolution_pk, manual.resolution_pk}
    assert "autocorrelation" in payload["text"]
    assert "prediction interval" in payload["text"]
    assert set(payload["applied_resolution_pks"]) == {auto.resolution_pk, manual.resolution_pk}
    assert len(repo.list_golden_transcript_resolution_links(result.golden_pk)) == 2


def test_stage75_unresolved_and_manual_rejected_keep_raw_text(tmp_path: Path):
    repo, lecture, segments, review, materializer = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    _unresolved(repo, ambiguity)
    first = materializer.materialize(lecture_id=lecture.lecture_id)
    assert "order correlation" in _payload(first)["text"]
    assert first.applied_resolution_count == 0

    review.reject(ambiguity_pk=ambiguity.ambiguity_pk, reason="Candidate disproved.")
    second = materializer.materialize(lecture_id=lecture.lecture_id)
    assert second.version_number == 2  # review snapshot changed and is frozen for provenance
    assert "order correlation" in _payload(second)["text"]
    assert second.applied_resolution_count == 0
    assert repo.list_golden_transcript_resolution_links(second.golden_pk) == []


def test_stage75_same_snapshot_reuses_exact_version_without_overwrite(tmp_path: Path):
    repo, lecture, _, _, materializer = _setup(tmp_path)
    first = materializer.materialize(lecture_id=lecture.lecture_id)
    first_bytes = Path(first.artifact_path).read_bytes()
    first_text_bytes = Path(first.text_path).read_bytes()

    second = materializer.materialize(lecture_id=lecture.lecture_id)
    assert second.reused is True
    assert second.golden_pk == first.golden_pk
    assert second.version_number == 1
    assert Path(first.artifact_path).read_bytes() == first_bytes
    assert Path(first.text_path).read_bytes() == first_text_bytes
    assert len(repo.list_golden_transcript_versions(lecture.lecture_pk)) == 1


def test_stage75_new_accepted_resolution_creates_v2_and_never_overwrites_v1(tmp_path: Path):
    repo, lecture, segments, review, materializer = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
    )
    _unresolved(repo, ambiguity)
    v1 = materializer.materialize(lecture_id=lecture.lecture_id)
    v1_json = Path(v1.artifact_path).read_bytes()
    v1_text = Path(v1.text_path).read_bytes()
    assert "order correlation" in _payload(v1)["text"]

    accepted = review.accept(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_pk=candidate.candidate_pk,
        reason="Verified.",
    ).resolution
    v2 = materializer.materialize(lecture_id=lecture.lecture_id)
    assert v2.version_number == 2
    assert v2.golden_pk != v1.golden_pk
    assert accepted.resolution_pk in v2.applied_resolution_pks
    assert "autocorrelation" in _payload(v2)["text"]
    assert Path(v1.artifact_path).read_bytes() == v1_json
    assert Path(v1.text_path).read_bytes() == v1_text


def test_stage75_stale_detector_resolutions_never_enter_current_golden(tmp_path: Path):
    repo, lecture, segments, _, materializer = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="order correlation",
        candidate_text="autocorrelation",
        detector_version="stage721-detector-v2",
    )
    stale_resolution = _auto(repo, ambiguity, candidate)

    result = materializer.materialize(lecture_id=lecture.lecture_id)
    payload = _payload(result)
    assert "order correlation" in payload["text"]
    assert stale_resolution.resolution_pk not in result.applied_resolution_pks
    assert repo.list_golden_transcript_resolution_links(result.golden_pk) == []


def test_stage75_tampered_json_or_text_is_detected_instead_of_regenerated(tmp_path: Path):
    _, lecture, _, _, materializer = _setup(tmp_path)
    result = materializer.materialize(lecture_id=lecture.lecture_id)
    artifact = Path(result.artifact_path)
    artifact.write_text("{}\n", encoding="utf-8")
    with pytest.raises(GoldenTranscriptIntegrityError, match="SHA-256 mismatch"):
        materializer.materialize(lecture_id=lecture.lecture_id)


def test_stage75_artifact_sha_and_text_sha_are_exact(tmp_path: Path):
    _, lecture, _, _, materializer = _setup(tmp_path)
    result = materializer.materialize(lecture_id=lecture.lecture_id)
    artifact_bytes = Path(result.artifact_path).read_bytes()
    text_bytes = Path(result.text_path).read_bytes()
    assert hashlib.sha256(artifact_bytes).hexdigest() == result.sha256
    assert hashlib.sha256(text_bytes).hexdigest() == result.text_sha256
    payload = _payload(result)
    assert payload["text_sha256"] == result.text_sha256


def test_stage75_repository_persists_exact_global_output_spans(tmp_path: Path):
    repo, lecture, segments, _, materializer = _setup(tmp_path)
    ambiguity, candidate = _ambiguity_candidate(
        repo,
        lecture_pk=lecture.lecture_pk,
        segment=segments[1],
        raw_text="prediction internal",
        candidate_text="prediction interval",
    )
    resolution = _auto(repo, ambiguity, candidate)
    result = materializer.materialize(lecture_id=lecture.lecture_id)
    payload = _payload(result)
    link = repo.list_golden_transcript_resolution_links(result.golden_pk)[0]
    lineage = payload["applied_resolutions"][0]
    assert link.resolution_pk == resolution.resolution_pk
    assert link.output_start_char == lineage["output_start_char"]
    assert link.output_end_char == lineage["output_end_char"]
    assert payload["text"][link.output_start_char:link.output_end_char] == "prediction interval"
