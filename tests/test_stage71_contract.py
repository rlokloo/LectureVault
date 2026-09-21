from __future__ import annotations

from datetime import date
import sqlite3

import pytest

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.transcript import (
    ResolutionOverlay,
    apply_resolution_overlays,
    raw_transcript_snapshot_hash,
    resolution_snapshot_hash,
)


def _course() -> CourseConfig:
    return CourseConfig(
        code="TSDA",
        slug="time_series_data_analysis",
        term="2026F",
        name_ko="시계열데이터분석및실습",
        name_en="Time Series Data Analysis and Practice",
        professor_id="Professor N",
        lectures_per_week=2,
        default_duration_min=120,
        total_weeks=15,
        current_week=3,
    )


def _repo(tmp_path):
    db_path = tmp_path / "lecturevault.sqlite3"
    initialize_database(db_path)
    repo = LectureVaultRepository(db_path)
    course = repo.ensure_course(_course())
    lecture, _ = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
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
                "end_sec": 5.0,
                "text": "We estimate the order correlation before forecasting.",
                "language": "en",
            }
        ],
    )
    return db_path, repo, course, lecture, segments[0]


def _lexicon_term(repo: LectureVaultRepository, course_pk: str, tmp_path):
    build = repo.upsert_course_lexicon_build(
        course_pk=course_pk,
        input_hash="a" * 64,
        extractor_version="stage611-v3",
        artifact_path=tmp_path / "lexicon.json",
        term_count=1,
        alias_count=1,
        evidence_count=1,
        visual_analysis_count=0,
    )
    terms = repo.replace_course_lexicon_terms(
        build_pk=build.build_pk,
        course_pk=course_pk,
        terms=[
            {
                "canonical_term": "autocorrelation",
                "normalized_term": "autocorrelation",
                "term_type": "TECHNICAL_TERM",
                "score": 10.0,
                "occurrence_count": 3,
                "resource_count": 2,
                "visual_support_count": 0,
                "aliases": [
                    {
                        "alias": "ACF",
                        "normalized_alias": "acf",
                    }
                ],
                "evidence": [],
            }
        ],
    )
    aliases = repo.list_course_lexicon_aliases(terms[0].term_pk)
    return terms[0], aliases[0]


def _ambiguity(repo: LectureVaultRepository, lecture_pk: str, segment):
    start = segment.text.index("order correlation")
    end = start + len("order correlation")
    return repo.create_transcript_ambiguity(
        lecture_pk=lecture_pk,
        segment_pk=segment.segment_pk,
        raw_start_char=start,
        raw_end_char=end,
        raw_text="order correlation",
        ambiguity_type="TECHNICAL_TERM",
        detection_method="DETERMINISTIC",
        detector_version="stage71-contract-test",
        detection_score=0.92,
        start_sec=1.0,
        end_sec=2.0,
    )


def test_schema_v7_contains_normalized_stage7_tables(tmp_path):
    db_path, *_ = _repo(tmp_path)
    assert SCHEMA_VERSION == 18
    conn = sqlite3.connect(db_path)
    try:
        version = conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'schema_version'"
        ).fetchone()[0]
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    finally:
        conn.close()
    assert version == "18"
    assert {
        "transcript_ambiguities",
        "ambiguity_candidates",
        "ambiguity_evidence",
        "ambiguity_resolutions",
        "golden_transcript_versions",
        "golden_transcript_resolution_links",
    }.issubset(tables)


def test_raw_transcript_is_write_once_and_idempotent(tmp_path):
    _, repo, _, lecture, segment = _repo(tmp_path)
    again = repo.replace_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
        segments=[
            {
                "segment_id": "C0001",
                "start_sec": 0.0,
                "end_sec": 5.0,
                "text": segment.text,
                "language": "en",
            }
        ],
    )
    assert again[0].segment_pk == segment.segment_pk

    with pytest.raises(ValueError, match="RAW transcript is immutable"):
        repo.replace_transcript_segments(
            lecture_pk=lecture.lecture_pk,
            transcript_level="RAW",
            segments=[
                {
                    "segment_id": "C0001",
                    "start_sec": 0.0,
                    "end_sec": 5.0,
                    "text": "We estimate the autocorrelation before forecasting.",
                    "language": "en",
                }
            ],
        )


def test_ambiguity_must_match_exact_raw_span(tmp_path):
    _, repo, _, lecture, segment = _repo(tmp_path)
    ambiguity = _ambiguity(repo, lecture.lecture_pk, segment)
    assert ambiguity.raw_text == "order correlation"
    assert ambiguity.status == "DETECTED"

    with pytest.raises(ValueError, match="exactly match"):
        repo.create_transcript_ambiguity(
            lecture_pk=lecture.lecture_pk,
            segment_pk=segment.segment_pk,
            raw_start_char=ambiguity.raw_start_char,
            raw_end_char=ambiguity.raw_end_char,
            raw_text="autocorrelation",
            ambiguity_type="TECHNICAL_TERM",
            detection_method="DETERMINISTIC",
            detector_version="different-detector",
        )


def test_verified_and_unverified_candidate_contract(tmp_path):
    _, repo, course, lecture, segment = _repo(tmp_path)
    term, alias = _lexicon_term(repo, course.course_pk, tmp_path)
    ambiguity = _ambiguity(repo, lecture.lecture_pk, segment)

    verified = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="autocorrelation",
        candidate_source="LECTURE_LEXICON",
        generator_version="stage71-test",
        term_pk=term.term_pk,
        rank=1,
        lexical_score=0.8,
        context_score=0.9,
        final_score=0.95,
        eligible_for_auto_resolution=True,
    )
    assert verified.eligible_for_auto_resolution == 1

    alias_candidate = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="ACF",
        candidate_source="VALIDATED_ALIAS",
        generator_version="stage71-test",
        term_pk=term.term_pk,
        alias_pk=alias.alias_pk,
        rank=2,
        eligible_for_auto_resolution=True,
    )
    assert alias_candidate.alias_pk == alias.alias_pk

    with pytest.raises(ValueError, match="never be eligible"):
        repo.create_ambiguity_candidate(
            ambiguity_pk=ambiguity.ambiguity_pk,
            candidate_text="serial correlation",
            candidate_source="LLM_UNVERIFIED",
            generator_version="stage71-test",
            rank=3,
            eligible_for_auto_resolution=True,
        )


def test_unclear_marker_is_evidence_not_resolution_authority(tmp_path):
    _, repo, course, lecture, segment = _repo(tmp_path)
    term, _ = _lexicon_term(repo, course.course_pk, tmp_path)
    ambiguity = _ambiguity(repo, lecture.lecture_pk, segment)
    candidate = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="autocorrelation",
        candidate_source="LECTURE_LEXICON",
        generator_version="stage71-test",
        term_pk=term.term_pk,
        rank=1,
        eligible_for_auto_resolution=True,
    )
    marker = repo.create_marker(
        lecture_pk=lecture.lecture_pk,
        timestamp_sec=1.5,
        marker_type="UNCLEAR",
    )
    evidence = repo.create_ambiguity_evidence(
        candidate_pk=candidate.candidate_pk,
        evidence_type="UNCLEAR_MARKER",
        marker_pk=marker.marker_pk,
        excerpt="UNCLEAR marker near the candidate span",
        strength=0.7,
    )
    assert evidence.marker_pk == marker.marker_pk
    assert repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk) is None


def test_auto_resolution_requires_verified_auto_eligible_candidate(tmp_path):
    _, repo, course, lecture, segment = _repo(tmp_path)
    term, _ = _lexicon_term(repo, course.course_pk, tmp_path)
    ambiguity = _ambiguity(repo, lecture.lecture_pk, segment)
    verified = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="autocorrelation",
        candidate_source="LECTURE_LEXICON",
        generator_version="stage71-test",
        term_pk=term.term_pk,
        rank=1,
        eligible_for_auto_resolution=True,
    )
    unverified = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="serial correlation",
        candidate_source="LLM_UNVERIFIED",
        generator_version="stage71-test",
        rank=2,
        eligible_for_auto_resolution=False,
    )

    with pytest.raises(ValueError, match="never be AUTO_RESOLVED"):
        repo.create_ambiguity_resolution(
            ambiguity_pk=ambiguity.ambiguity_pk,
            selected_candidate_pk=unverified.candidate_pk,
            resolved_text="serial correlation",
            resolution_status="AUTO_RESOLVED",
            resolution_method="LLM",
            resolver_version="stage71-test",
            confidence=0.99,
            auto_resolution_eligible=True,
        )

    resolved = repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        selected_candidate_pk=verified.candidate_pk,
        resolved_text="autocorrelation",
        resolution_status="AUTO_RESOLVED",
        resolution_method="LLM",
        resolver_version="stage71-test",
        confidence=0.995,
        auto_resolution_eligible=True,
    )
    assert resolved.resolution_status == "AUTO_RESOLVED"
    assert repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk) == resolved


def test_resolution_history_is_append_only_and_review_states_preserve_raw(tmp_path):
    _, repo, _, lecture, segment = _repo(tmp_path)
    ambiguity = _ambiguity(repo, lecture.lecture_pk, segment)
    first = repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        resolution_status="REVIEW_REQUIRED",
        resolution_method="LLM",
        resolver_version="stage71-test",
        confidence=0.7,
        reason="insufficient margin",
    )
    second = repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        resolution_status="UNRESOLVED",
        resolution_method="DETERMINISTIC",
        resolver_version="stage71-test-2",
        reason="no verified candidate",
    )
    history = repo.list_ambiguity_resolutions(ambiguity.ambiguity_pk)
    assert [item.resolution_pk for item in history] == [first.resolution_pk, second.resolution_pk]
    assert all(item.resolved_text is None for item in history)
    raw = repo.list_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
    )[0]
    assert raw.segment_pk == segment.segment_pk
    assert raw.text == segment.text


def test_overlay_applies_only_auto_or_manual_acceptance(tmp_path):
    _, _, _, _, segment = _repo(tmp_path)
    start = segment.text.index("order correlation")
    end = start + len("order correlation")
    overlays = [
        ResolutionOverlay(
            resolution_pk="r-review",
            raw_start_char=start,
            raw_end_char=end,
            raw_text="order correlation",
            resolved_text=None,
            resolution_status="REVIEW_REQUIRED",
        )
    ]
    assert apply_resolution_overlays(segment.text, overlays) == segment.text

    overlays.append(
        ResolutionOverlay(
            resolution_pk="r-auto",
            raw_start_char=start,
            raw_end_char=end,
            raw_text="order correlation",
            resolved_text="autocorrelation",
            resolution_status="AUTO_RESOLVED",
        )
    )
    assert "autocorrelation" in apply_resolution_overlays(segment.text, overlays)


def test_golden_versions_freeze_applied_resolution_lineage(tmp_path):
    _, repo, course, lecture, segment = _repo(tmp_path)
    term, _ = _lexicon_term(repo, course.course_pk, tmp_path)
    ambiguity = _ambiguity(repo, lecture.lecture_pk, segment)
    candidate = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="autocorrelation",
        candidate_source="LECTURE_LEXICON",
        generator_version="stage71-test",
        term_pk=term.term_pk,
        rank=1,
        eligible_for_auto_resolution=True,
    )
    resolution = repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        selected_candidate_pk=candidate.candidate_pk,
        resolved_text="autocorrelation",
        resolution_status="AUTO_RESOLVED",
        resolution_method="LLM",
        resolver_version="stage71-test",
        confidence=0.995,
        auto_resolution_eligible=True,
    )
    raw_segments = repo.list_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
    )
    raw_hash = raw_transcript_snapshot_hash(raw_segments)
    resolution_hash = resolution_snapshot_hash([resolution])
    artifact = tmp_path / "golden_v1.json"
    artifact.write_text("{}", encoding="utf-8")

    golden = repo.create_golden_transcript_version(
        lecture_pk=lecture.lecture_pk,
        raw_snapshot_hash=raw_hash,
        resolution_snapshot_hash=resolution_hash,
        artifact_path=artifact,
        sha256="b" * 64,
        producer_version="0.12.0",
        resolution_pks=[resolution.resolution_pk],
    )
    assert golden.version_number == 1
    links = repo.list_golden_transcript_resolution_links(golden.golden_pk)
    assert [link.resolution_pk for link in links] == [resolution.resolution_pk]

    # Exact same frozen snapshot is idempotent rather than overwriting or
    # manufacturing another version.
    same = repo.create_golden_transcript_version(
        lecture_pk=lecture.lecture_pk,
        raw_snapshot_hash=raw_hash,
        resolution_snapshot_hash=resolution_hash,
        artifact_path=artifact,
        sha256="b" * 64,
        producer_version="0.12.0",
        resolution_pks=[resolution.resolution_pk],
    )
    assert same.golden_pk == golden.golden_pk
    assert len(repo.list_golden_transcript_versions(lecture.lecture_pk)) == 1


def test_nonaccepted_resolution_cannot_enter_golden_lineage(tmp_path):
    _, repo, _, lecture, segment = _repo(tmp_path)
    ambiguity = _ambiguity(repo, lecture.lecture_pk, segment)
    unresolved = repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        resolution_status="UNRESOLVED",
        resolution_method="DETERMINISTIC",
        resolver_version="stage71-test",
    )
    raw_hash = raw_transcript_snapshot_hash([segment])
    unresolved_hash = resolution_snapshot_hash([unresolved])
    with pytest.raises(ValueError, match="only AUTO_RESOLVED or MANUALLY_ACCEPTED"):
        repo.create_golden_transcript_version(
            lecture_pk=lecture.lecture_pk,
            raw_snapshot_hash=raw_hash,
            resolution_snapshot_hash=unresolved_hash,
            artifact_path=tmp_path / "not-valid.json",
            sha256="c" * 64,
            producer_version="0.12.0",
            resolution_pks=[unresolved.resolution_pk],
        )
