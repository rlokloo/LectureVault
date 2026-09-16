from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.transcript.review import (
    HUMAN_REVIEW_VERSION,
    RESOLVED_VIEW_VERSION,
    TranscriptReviewService,
)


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


def _setup(tmp_path: Path, *, detector_version: str = DETECTOR_VERSION):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    cfg = _course()
    course = repo.ensure_course(cfg)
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
                "text": "We start with a simple model.",
                "language": "en",
            },
            {
                "segment_id": "C0002",
                "start_sec": 30.0,
                "end_sec": 60.0,
                "text": "This time series is depression prediction.",
                "language": "en",
            },
        ],
    )
    target = segments[1]
    raw = "time series is depression"
    start = target.text.index(raw)
    ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture.lecture_pk,
        segment_pk=target.segment_pk,
        raw_start_char=start,
        raw_end_char=start + len(raw),
        raw_text=raw,
        ambiguity_type="TECHNICAL_TERM",
        detection_method="DETERMINISTIC_FUZZY_TECHNICAL_TERM",
        detector_version=detector_version,
        detection_score=0.957143,
    )
    candidate = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="Time Series Regression",
        candidate_source="PRIMARY_RESOURCE",
        generator_version=GENERATOR_VERSION,
        rank=1,
        lexical_score=0.857143,
        context_score=0.0,
        final_score=0.957143,
        eligible_for_auto_resolution=True,
    )
    return repo, lecture, segments, ambiguity, candidate


def _service(repo: LectureVaultRepository) -> TranscriptReviewService:
    return TranscriptReviewService(repository=repo, detector_version=DETECTOR_VERSION)


def _unresolved(repo, ambiguity):
    return repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        resolution_status="UNRESOLVED",
        resolution_method="LLM",
        resolver_version="stage73-resolver-v1:test",
        confidence=0.99,
        reason="No safe resolution.",
    )


def _auto(repo, ambiguity, candidate):
    return repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        resolution_status="AUTO_RESOLVED",
        resolution_method="LLM",
        resolver_version="stage73-resolver-v1:test",
        selected_candidate_pk=candidate.candidate_pk,
        resolved_text=candidate.candidate_text,
        confidence=0.995,
        auto_resolution_eligible=True,
        reason="All AUTO gates passed.",
    )


def test_stage74_manual_accept_candidate_appends_and_resolved_view_applies_without_mutating_raw(tmp_path: Path):
    repo, lecture, _, ambiguity, candidate = _setup(tmp_path)
    _unresolved(repo, ambiguity)
    before = repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")

    result = _service(repo).accept(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_pk=candidate.candidate_pk,
        reason="Verified against audio.",
    )
    view = _service(repo).resolved_view(lecture_id=lecture.lecture_id)
    after = repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")

    assert result.reused is False
    assert result.resolution.resolution_status == "MANUALLY_ACCEPTED"
    assert result.resolution.resolution_method == "HUMAN"
    assert result.resolution.resolver_version == HUMAN_REVIEW_VERSION
    assert result.resolution.reviewed_at is not None
    assert "This Time Series Regression prediction." in view.text
    assert view.applied_resolution_count == 1
    assert view.pending_ambiguity_count == 0
    assert before == after


def test_stage74_manual_accept_custom_human_text_without_candidate_is_allowed(tmp_path: Path):
    repo, lecture, _, ambiguity, _ = _setup(tmp_path)
    _unresolved(repo, ambiguity)
    result = _service(repo).accept(
        ambiguity_pk=ambiguity.ambiguity_pk,
        resolved_text="time-series regression",
        reason="Human verified exact wording.",
    )
    view = _service(repo).resolved_view(lecture_id=lecture.lecture_id)
    assert result.resolution.selected_candidate_pk is None
    assert result.resolution.resolved_text == "time-series regression"
    assert "This time-series regression prediction." in view.text


def test_stage74_repeating_identical_manual_accept_reuses_current_resolution(tmp_path: Path):
    repo, _, _, ambiguity, candidate = _setup(tmp_path)
    _unresolved(repo, ambiguity)
    service = _service(repo)
    first = service.accept(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_pk=candidate.candidate_pk,
        reason="Verified.",
    )
    second = service.accept(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_pk=candidate.candidate_pk,
        reason="Verified.",
    )
    assert first.resolution.resolution_pk == second.resolution.resolution_pk
    assert second.reused is True
    assert len(repo.list_ambiguity_resolutions(ambiguity.ambiguity_pk)) == 2  # LLM + HUMAN


def test_stage74_changed_human_decision_appends_history_instead_of_overwriting(tmp_path: Path):
    repo, lecture, _, ambiguity, candidate = _setup(tmp_path)
    _unresolved(repo, ambiguity)
    service = _service(repo)
    accepted = service.accept(ambiguity_pk=ambiguity.ambiguity_pk, candidate_pk=candidate.candidate_pk)
    rejected = service.reject(ambiguity_pk=ambiguity.ambiguity_pk, reason="Audio review disproved it.")

    history = repo.list_ambiguity_resolutions(ambiguity.ambiguity_pk)
    assert len(history) == 3
    assert accepted.resolution.resolution_pk != rejected.resolution.resolution_pk
    assert history[-1].resolution_status == "MANUALLY_REJECTED"
    view = service.resolved_view(lecture_id=lecture.lecture_id)
    assert view.applied_resolution_count == 0
    assert view.raw_preserving_ambiguity_count == 1
    assert view.segments[1].resolved_text == view.segments[1].raw_text


def test_stage74_manual_reject_can_override_auto_resolution_and_restore_raw_view(tmp_path: Path):
    repo, lecture, _, ambiguity, candidate = _setup(tmp_path)
    _auto(repo, ambiguity, candidate)
    service = _service(repo)
    assert "Time Series Regression" in service.resolved_view(lecture_id=lecture.lecture_id).text
    service.reject(ambiguity_pk=ambiguity.ambiguity_pk, reason="Human rejected AUTO correction.")
    view = service.resolved_view(lecture_id=lecture.lecture_id)
    assert "time series is depression" in view.text
    assert "Time Series Regression" not in view.text


def test_stage74_default_review_queue_contains_unresolved_but_excludes_auto_and_manual(tmp_path: Path):
    repo, lecture, _, ambiguity, candidate = _setup(tmp_path)
    _unresolved(repo, ambiguity)
    service = _service(repo)
    items = service.list_queue(lecture_id=lecture.lecture_id)
    assert [item.ambiguity_pk for item in items] == [ambiguity.ambiguity_pk]
    assert items[0].current_resolution_status == "UNRESOLVED"
    assert items[0].candidates[0].candidate_pk == candidate.candidate_pk

    service.accept(ambiguity_pk=ambiguity.ambiguity_pk, candidate_pk=candidate.candidate_pk)
    assert service.list_queue(lecture_id=lecture.lecture_id) == []
    assert len(service.list_queue(lecture_id=lecture.lecture_id, include_manual=True)) == 1


def test_stage74_review_queue_can_include_auto_for_human_override(tmp_path: Path):
    repo, lecture, _, ambiguity, candidate = _setup(tmp_path)
    _auto(repo, ambiguity, candidate)
    service = _service(repo)
    assert service.list_queue(lecture_id=lecture.lecture_id) == []
    items = service.list_queue(lecture_id=lecture.lecture_id, include_auto=True)
    assert len(items) == 1
    assert items[0].current_resolution_status == "AUTO_RESOLVED"


def test_stage74_stale_detector_ambiguity_cannot_be_manually_reviewed(tmp_path: Path):
    repo, _, _, ambiguity, candidate = _setup(tmp_path, detector_version="stage72-detector-v1")
    with pytest.raises(ValueError, match="current ambiguity detector version"):
        _service(repo).accept(ambiguity_pk=ambiguity.ambiguity_pk, candidate_pk=candidate.candidate_pk)


def test_stage74_resolved_view_ignores_stale_detector_rows(tmp_path: Path):
    repo, lecture, _, _, _ = _setup(tmp_path, detector_version="stage72-detector-v1")
    service = _service(repo)
    view = service.resolved_view(lecture_id=lecture.lecture_id)
    assert view.ambiguity_count == 0
    assert view.applied_resolution_count == 0
    assert view.pending_ambiguity_count == 0


def test_stage74_unresolved_is_raw_preserving_and_pending_metadata_is_retained(tmp_path: Path):
    repo, lecture, _, ambiguity, _ = _setup(tmp_path)
    _unresolved(repo, ambiguity)
    view = _service(repo).resolved_view(lecture_id=lecture.lecture_id)
    target = view.segments[1]
    assert target.raw_text == target.resolved_text
    assert target.pending_ambiguity_pks == (ambiguity.ambiguity_pk,)
    assert target.raw_preserving_ambiguity_pks == (ambiguity.ambiguity_pk,)
    assert view.pending_ambiguity_count == 1


def test_stage74_manual_candidate_and_mismatched_explicit_text_is_rejected(tmp_path: Path):
    repo, _, _, ambiguity, candidate = _setup(tmp_path)
    with pytest.raises(ValueError, match="exactly equal candidate_text"):
        _service(repo).accept(
            ambiguity_pk=ambiguity.ambiguity_pk,
            candidate_pk=candidate.candidate_pk,
            resolved_text="Different text",
        )


def test_stage74_manual_accept_requires_candidate_or_text(tmp_path: Path):
    repo, _, _, ambiguity, _ = _setup(tmp_path)
    with pytest.raises(ValueError, match="candidate_pk or non-empty resolved_text"):
        _service(repo).accept(ambiguity_pk=ambiguity.ambiguity_pk)


def test_stage74_raw_hash_stays_constant_but_resolution_hash_changes_after_review(tmp_path: Path):
    repo, lecture, _, ambiguity, candidate = _setup(tmp_path)
    _unresolved(repo, ambiguity)
    service = _service(repo)
    before = service.resolved_view(lecture_id=lecture.lecture_id)
    service.accept(ambiguity_pk=ambiguity.ambiguity_pk, candidate_pk=candidate.candidate_pk)
    after = service.resolved_view(lecture_id=lecture.lecture_id)
    assert before.raw_snapshot_hash == after.raw_snapshot_hash
    assert before.resolution_snapshot_hash != after.resolution_snapshot_hash
    assert before.view_version == RESOLVED_VIEW_VERSION


def test_stage74_manual_reject_is_idempotent_for_identical_decision(tmp_path: Path):
    repo, _, _, ambiguity, _ = _setup(tmp_path)
    _unresolved(repo, ambiguity)
    service = _service(repo)
    first = service.reject(ambiguity_pk=ambiguity.ambiguity_pk, reason="Keep RAW.")
    second = service.reject(ambiguity_pk=ambiguity.ambiguity_pk, reason="Keep RAW.")
    assert first.resolution.resolution_pk == second.resolution.resolution_pk
    assert second.reused is True


def test_stage74_manual_accept_can_accept_llm_unverified_only_by_explicit_human_action(tmp_path: Path):
    repo, lecture, _, ambiguity, _ = _setup(tmp_path)
    unverified = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="Human Verified New Term",
        candidate_source="LLM_UNVERIFIED",
        generator_version="stage73-unverified-v1",
        rank=2,
        eligible_for_auto_resolution=False,
    )
    result = _service(repo).accept(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_pk=unverified.candidate_pk,
        reason="Human independently verified against the audio.",
    )
    assert result.resolution.resolution_status == "MANUALLY_ACCEPTED"
    assert result.resolution.selected_candidate_pk == unverified.candidate_pk
    assert "Human Verified New Term" in _service(repo).resolved_view(lecture_id=lecture.lecture_id).text


def test_stage74_detected_without_resolution_is_pending_and_raw_preserving(tmp_path: Path):
    repo, lecture, _, ambiguity, _ = _setup(tmp_path)
    view = _service(repo).resolved_view(lecture_id=lecture.lecture_id)
    assert view.pending_ambiguity_count == 1
    assert view.raw_preserving_ambiguity_count == 1
    assert view.segments[1].pending_ambiguity_pks == (ambiguity.ambiguity_pk,)
    assert view.segments[1].raw_preserving_ambiguity_pks == (ambiguity.ambiguity_pk,)


def test_stage74_cli_commands_are_registered():
    from lecturevault.app import build_parser

    parser = build_parser()
    cases = [
        (["review-ambiguities", "--lecture-id", "L01"], "cmd_review_ambiguities"),
        (["accept-resolution", "--ambiguity-pk", "A1", "--resolved-text", "term"], "cmd_accept_resolution"),
        (["reject-resolution", "--ambiguity-pk", "A1"], "cmd_reject_resolution"),
        (["show-resolved-transcript", "--lecture-id", "L01"], "cmd_show_resolved_transcript"),
    ]
    for argv, expected in cases:
        args = parser.parse_args(argv)
        assert args.func.__name__ == expected
