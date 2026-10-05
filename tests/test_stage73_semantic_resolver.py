from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lecturevault.config import (
    AmbiguityDetectionConfig,
    AmbiguityResolutionConfig,
    CourseConfig,
)
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.transcript.resolver import (
    AmbiguityResolutionError,
    AmbiguityResolutionProcessor,
    OpenAIAmbiguityResolver,
)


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


def _setup_case(
    tmp_path: Path,
    *,
    raw_text: str = "This time series is depression.",
    candidate_text: str = "Time Series Regression",
    detector_version: str = "stage77-detector-v4",
    generator_version: str = "stage77-candidates-v4:fixture",
    candidate_auto_eligible: bool = True,
    detection_score: float = 0.957143,
    lexical_score: float = 0.857143,
    final_score: float = 0.957143,
    primary_evidence: bool = True,
    add_second_candidate: bool = False,
    second_final_score: float = 0.90,
):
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
                "text": raw_text,
                "language": "en",
            },
            {
                "segment_id": "C0003",
                "start_sec": 60.0,
                "end_sec": 90.0,
                "text": "Then we estimate the regression coefficients.",
                "language": "en",
            },
        ],
    )
    target_segment = segments[1]

    primary = repo.ensure_resource(
        course_pk=course.course_pk,
        resource_type="LECTURE_SLIDE",
        file_path_or_url=str(tmp_path / "primary.pptx"),
        file_name="W4_D1-Time Series Regression-Part 1.pptx",
        mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        sha256="a" * 64,
    )
    version = repo.create_resource_version(
        resource_pk=primary.resource_pk,
        sha256="a" * 64,
        preserved_path=None,
        file_size=1,
        parser_name="pptx",
        parser_version="stage5-v1",
        parse_status="PARSED",
        parsed_artifact_path=tmp_path / "primary.json",
        warning_count=0,
        indexed_at="now",
    )
    block = repo.replace_resource_blocks(
        version_pk=version.version_pk,
        resource_pk=primary.resource_pk,
        blocks=[{
            "block_id": "S0001",
            "ordinal": 1,
            "block_type": "SLIDE",
            "locator": {"slide": 2},
            "text": "Time Series Regression and prediction error",
            "metadata": {},
        }],
    )[0]
    repo.upsert_lecture_resource_binding(
        lecture_pk=lecture.lecture_pk,
        resource_pk=primary.resource_pk,
        version_pk=version.version_pk,
    )

    lex_artifact = tmp_path / "lexicon.json"
    lex_artifact.write_text("{}", encoding="utf-8")
    build = repo.upsert_course_lexicon_build(
        course_pk=course.course_pk,
        input_hash="c" * 64,
        extractor_version="stage611-v3",
        artifact_path=lex_artifact,
        term_count=2 if add_second_candidate else 1,
        alias_count=0,
        evidence_count=2 if add_second_candidate else 1,
        visual_analysis_count=0,
    )
    term_payload = [{
        "canonical_term": candidate_text,
        "normalized_term": candidate_text.lower(),
        "term_type": "TECHNICAL_TERM",
        "score": 12.0,
        "occurrence_count": 4,
        "resource_count": 1,
        "visual_support_count": 0,
        "aliases": [],
        "evidence": [{
            "source_type": "RESOURCE_BLOCK",
            "resource_pk": primary.resource_pk,
            "version_pk": version.version_pk,
            "block_pk": block.block_pk,
            "resource_type": primary.resource_type,
            "resource_name": primary.file_name,
            "locator": {"slide": 2},
            "matched_text": candidate_text,
            "weight": 3.0,
        }],
    }]
    if add_second_candidate:
        term_payload.append({
            "canonical_term": "Time Series Forecasting",
            "normalized_term": "time series forecasting",
            "term_type": "TECHNICAL_TERM",
            "score": 10.0,
            "occurrence_count": 3,
            "resource_count": 1,
            "visual_support_count": 0,
            "aliases": [],
            "evidence": [{
                "source_type": "RESOURCE_BLOCK",
                "resource_pk": primary.resource_pk,
                "version_pk": version.version_pk,
                "block_pk": block.block_pk,
                "resource_type": primary.resource_type,
                "resource_name": primary.file_name,
                "locator": {"slide": 2},
                "matched_text": "Time Series Forecasting",
                "weight": 3.0,
            }],
        })
    terms = repo.replace_course_lexicon_terms(
        build_pk=build.build_pk,
        course_pk=course.course_pk,
        terms=term_payload,
    )

    start = raw_text.index("time series is depression") if "time series is depression" in raw_text else 0
    span_text = "time series is depression" if "time series is depression" in raw_text else raw_text
    ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture.lecture_pk,
        segment_pk=target_segment.segment_pk,
        raw_start_char=start,
        raw_end_char=start + len(span_text),
        raw_text=span_text,
        ambiguity_type="TECHNICAL_TERM",
        detection_method="DETERMINISTIC_FUZZY_TECHNICAL_TERM",
        detector_version=detector_version,
        detection_score=detection_score,
    )
    candidate = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text=candidate_text,
        candidate_source="PRIMARY_RESOURCE",
        generator_version=generator_version,
        term_pk=terms[0].term_pk,
        rank=1,
        lexical_score=lexical_score,
        context_score=0.0,
        final_score=final_score,
        eligible_for_auto_resolution=candidate_auto_eligible,
    )
    repo.create_ambiguity_evidence(
        candidate_pk=candidate.candidate_pk,
        evidence_type="COURSE_LEXICON",
        excerpt=candidate_text,
        strength=0.9,
    )
    if primary_evidence:
        repo.create_ambiguity_evidence(
            candidate_pk=candidate.candidate_pk,
            evidence_type="PRIMARY_RESOURCE",
            resource_pk=primary.resource_pk,
            version_pk=version.version_pk,
            block_pk=block.block_pk,
            excerpt="Time Series Regression",
            strength=1.0,
        )

    second_candidate = None
    if add_second_candidate:
        second_candidate = repo.create_ambiguity_candidate(
            ambiguity_pk=ambiguity.ambiguity_pk,
            candidate_text="Time Series Forecasting",
            candidate_source="PRIMARY_RESOURCE",
            generator_version=generator_version,
            term_pk=terms[1].term_pk,
            rank=2,
            lexical_score=0.84,
            context_score=0.0,
            final_score=second_final_score,
            eligible_for_auto_resolution=True,
        )
        repo.create_ambiguity_evidence(
            candidate_pk=second_candidate.candidate_pk,
            evidence_type="PRIMARY_RESOURCE",
            resource_pk=primary.resource_pk,
            version_pk=version.version_pk,
            block_pk=block.block_pk,
            excerpt="Time Series Forecasting",
            strength=1.0,
        )

    return repo, cfg, lecture, target_segment, ambiguity, candidate, second_candidate


class _FixtureResponses:
    def __init__(self, decision_factory):
        self.decision_factory = decision_factory
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        input_text = kwargs["input"][0]["content"][0]["text"]
        payload = json.loads(input_text.split("INPUT_JSON:\n", 1)[1])
        decisions = [self.decision_factory(row) for row in payload["ambiguities"]]
        return SimpleNamespace(
            output_text=json.dumps({"decisions": decisions}),
            usage={"input_tokens": 1200, "output_tokens": 120},
            id="req-stage73-fixture",
        )


def _processor(tmp_path: Path, repo, responses, *, resolution_config=None):
    detection = AmbiguityDetectionConfig()
    resolution = resolution_config or AmbiguityResolutionConfig()
    backend = OpenAIAmbiguityResolver(
        config=resolution,
        cache_dir=tmp_path / "stage73_cache",
        client=SimpleNamespace(responses=responses),
    )
    return AmbiguityResolutionProcessor(
        repository=repo,
        detection_config=detection,
        resolution_config=resolution,
        resolver=backend,
    )


def _supported(row, *, confidence=0.995, support="STRONG"):
    return {
        "ambiguity_pk": row["ambiguity_pk"],
        "judgment": "SUPPORTED_CORRECTION",
        "selected_candidate_pk": row["candidates"][0]["candidate_pk"],
        "current_lecture_support": support,
        "confidence": confidence,
        "unverified_suggestion": None,
        "reason": "RAW span matches the current regression term.",
    }


def test_stage73_strong_verified_candidate_auto_resolves_without_mutating_raw(tmp_path: Path):
    repo, _, lecture, raw_segment, ambiguity, candidate, _ = _setup_case(tmp_path)
    before = repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")
    responses = _FixtureResponses(lambda row: _supported(row))
    report = _processor(tmp_path, repo, responses).resolve(lecture_id=lecture.lecture_id)
    after = repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")

    assert report.auto_resolved_count == 1
    assert report.review_required_count == 0
    record = report.decisions[0]
    assert record.resolution_status == "AUTO_RESOLVED"
    assert record.selected_candidate_pk == candidate.candidate_pk
    assert record.auto_gate_passed is True
    current = repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk)
    assert current is not None
    assert current.resolved_text == "Time Series Regression"
    assert [(s.segment_pk, s.text) for s in before] == [(s.segment_pk, s.text) for s in after]
    assert after[1].segment_pk == raw_segment.segment_pk


def test_stage73_llm_confidence_alone_cannot_bypass_detector_auto_gate(tmp_path: Path):
    repo, _, lecture, _, _, _, _ = _setup_case(
        tmp_path,
        candidate_auto_eligible=False,
    )
    responses = _FixtureResponses(lambda row: _supported(row, confidence=1.0))
    report = _processor(tmp_path, repo, responses).resolve(lecture_id=lecture.lecture_id)
    record = report.decisions[0]
    assert record.resolution_status == "REVIEW_REQUIRED"
    assert record.auto_gate_passed is False
    assert "detector_candidate_not_auto_eligible" in record.auto_gate_reasons


def test_stage73_primary_evidence_is_required_for_auto_resolution(tmp_path: Path):
    repo, _, lecture, _, _, _, _ = _setup_case(tmp_path, primary_evidence=False)
    responses = _FixtureResponses(lambda row: _supported(row))
    report = _processor(tmp_path, repo, responses).resolve(lecture_id=lecture.lecture_id)
    record = report.decisions[0]
    assert record.resolution_status == "REVIEW_REQUIRED"
    assert "primary_evidence_required" in record.auto_gate_reasons


def test_stage73_candidate_margin_blocks_automatic_resolution(tmp_path: Path):
    repo, _, lecture, _, _, _, _ = _setup_case(
        tmp_path,
        add_second_candidate=True,
        second_final_score=0.92,
    )
    responses = _FixtureResponses(lambda row: _supported(row))
    report = _processor(tmp_path, repo, responses).resolve(lecture_id=lecture.lecture_id)
    record = report.decisions[0]
    assert record.resolution_status == "REVIEW_REQUIRED"
    assert "candidate_margin_below_threshold" in record.auto_gate_reasons


def test_stage73_partial_support_is_review_required_even_with_high_confidence(tmp_path: Path):
    repo, _, lecture, _, _, _, _ = _setup_case(tmp_path)
    responses = _FixtureResponses(lambda row: _supported(row, confidence=1.0, support="PARTIAL"))
    report = _processor(tmp_path, repo, responses).resolve(lecture_id=lecture.lecture_id)
    assert report.decisions[0].resolution_status == "REVIEW_REQUIRED"
    assert "llm_support_not_strong" in report.decisions[0].auto_gate_reasons


def test_stage73_no_safe_resolution_preserves_raw_and_marks_unresolved(tmp_path: Path):
    repo, _, lecture, _, ambiguity, _, _ = _setup_case(tmp_path)

    def decision(row):
        return {
            "ambiguity_pk": row["ambiguity_pk"],
            "judgment": "NO_SAFE_RESOLUTION",
            "selected_candidate_pk": None,
            "current_lecture_support": "NONE",
            "confidence": 0.93,
            "unverified_suggestion": None,
            "reason": "No supplied candidate is safe.",
        }

    report = _processor(tmp_path, repo, _FixtureResponses(decision)).resolve(
        lecture_id=lecture.lecture_id
    )
    assert report.unresolved_count == 1
    current = repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk)
    assert current is not None
    assert current.resolution_status == "UNRESOLVED"
    assert current.resolved_text is None


def test_stage73_unverified_suggestion_is_persisted_but_never_auto_resolved(tmp_path: Path):
    repo, _, lecture, _, ambiguity, _, _ = _setup_case(tmp_path)

    def decision(row):
        return {
            "ambiguity_pk": row["ambiguity_pk"],
            "judgment": "NO_SAFE_RESOLUTION",
            "selected_candidate_pk": None,
            "current_lecture_support": "PARTIAL",
            "confidence": 0.97,
            "unverified_suggestion": "Dynamic Regression",
            "reason": "Possible alternative, not verified by supplied candidates.",
        }

    report = _processor(tmp_path, repo, _FixtureResponses(decision)).resolve(
        lecture_id=lecture.lecture_id
    )
    record = report.decisions[0]
    assert record.resolution_status == "UNRESOLVED"
    assert record.unverified_candidate_pk is not None
    candidates = repo.list_ambiguity_candidates(ambiguity.ambiguity_pk)
    unverified = [item for item in candidates if item.candidate_source == "LLM_UNVERIFIED"]
    assert len(unverified) == 1
    assert unverified[0].candidate_text == "Dynamic Regression"
    assert unverified[0].eligible_for_auto_resolution == 0


def test_stage73_ignores_old_detector_versions(tmp_path: Path):
    repo, _, lecture, raw_segment, _, _, _ = _setup_case(tmp_path)
    old_ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture.lecture_pk,
        segment_pk=raw_segment.segment_pk,
        raw_start_char=0,
        raw_end_char=4,
        raw_text=raw_segment.text[:4],
        ambiguity_type="TECHNICAL_TERM",
        detection_method="OLD",
        detector_version="stage72-detector-v1",
        detection_score=0.99,
    )
    responses = _FixtureResponses(lambda row: _supported(row))
    report = _processor(tmp_path, repo, responses).resolve(lecture_id=lecture.lecture_id)
    assert report.ambiguity_count == 1
    assert repo.get_current_ambiguity_resolution(old_ambiguity.ambiguity_pk) is None


def test_stage73_cache_reuse_is_idempotent_for_resolution_history(tmp_path: Path):
    repo, _, lecture, _, ambiguity, _, _ = _setup_case(tmp_path)
    responses = _FixtureResponses(lambda row: _supported(row))
    processor = _processor(tmp_path, repo, responses)
    first = processor.resolve(lecture_id=lecture.lecture_id)
    second = processor.resolve(lecture_id=lecture.lecture_id)
    assert responses.calls == 1
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert second.reused_resolution_count == 1
    history = repo.list_ambiguity_resolutions(ambiguity.ambiguity_pk)
    assert len(history) == 1
    assert history[0].resolution_pk == first.decisions[0].resolution_pk == second.decisions[0].resolution_pk


def test_stage73_unverified_suggestion_cache_rerun_does_not_duplicate_candidate_or_evidence(tmp_path: Path):
    repo, _, lecture, _, ambiguity, _, _ = _setup_case(tmp_path)

    def decision(row):
        return {
            "ambiguity_pk": row["ambiguity_pk"],
            "judgment": "NO_SAFE_RESOLUTION",
            "selected_candidate_pk": None,
            "current_lecture_support": "NONE",
            "confidence": 0.9,
            "unverified_suggestion": "Dynamic Regression",
            "reason": "Audit only.",
        }

    responses = _FixtureResponses(decision)
    processor = _processor(tmp_path, repo, responses)
    processor.resolve(lecture_id=lecture.lecture_id)
    processor.resolve(lecture_id=lecture.lecture_id)
    candidates = repo.list_ambiguity_candidates(ambiguity.ambiguity_pk)
    unverified = [item for item in candidates if item.candidate_source == "LLM_UNVERIFIED"]
    assert len(unverified) == 1
    evidence = repo.list_ambiguity_evidence(unverified[0].candidate_pk)
    assert len(evidence) == 1


def test_stage73_unknown_candidate_from_model_is_hard_error_and_persists_no_resolution(tmp_path: Path):
    repo, _, lecture, _, ambiguity, _, _ = _setup_case(tmp_path)

    def decision(row):
        return {
            "ambiguity_pk": row["ambiguity_pk"],
            "judgment": "SUPPORTED_CORRECTION",
            "selected_candidate_pk": "candidate_not_supplied",
            "current_lecture_support": "STRONG",
            "confidence": 1.0,
            "unverified_suggestion": None,
            "reason": "bad fixture",
        }

    with pytest.raises(AmbiguityResolutionError, match="unknown candidate_pk"):
        _processor(tmp_path, repo, _FixtureResponses(decision)).resolve(lecture_id=lecture.lecture_id)
    assert repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk) is None


def test_stage73_has_no_stt_runtime_dependency(tmp_path: Path, monkeypatch):
    import lecturevault.stt.openai_transcribe as stt_module

    def fail(*args, **kwargs):
        raise AssertionError("Stage 7.3 must not call STT")

    monkeypatch.setattr(stt_module.OpenAITranscribeBackend, "transcribe", fail, raising=False)
    repo, _, lecture, _, _, _, _ = _setup_case(tmp_path)
    report = _processor(tmp_path, repo, _FixtureResponses(lambda row: _supported(row))).resolve(
        lecture_id=lecture.lecture_id
    )
    assert report.auto_resolved_count == 1


def test_stage73_zero_ambiguities_is_noop_without_api_call(tmp_path: Path):
    db = tmp_path / "empty.sqlite3"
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
    repo.replace_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
        segments=[{
            "segment_id": "C0001",
            "start_sec": 0.0,
            "end_sec": 10.0,
            "text": "There is no detected technical ambiguity.",
            "language": "en",
        }],
    )
    responses = _FixtureResponses(lambda row: _supported(row))
    report = _processor(tmp_path, repo, responses).resolve(lecture_id=lecture.lecture_id)
    assert report.ambiguity_count == 0
    assert report.estimated_cost_usd == 0.0
    assert responses.calls == 0


class _BatchedResponses:
    def __init__(self, *, omit_once_batch_first_pk: str | None = None):
        self.omit_once_batch_first_pk = omit_once_batch_first_pk
        self.calls: list[tuple[str, ...]] = []
        self.attempts: dict[tuple[str, ...], int] = {}

    def create(self, **kwargs):
        input_text = kwargs["input"][0]["content"][0]["text"]
        payload = json.loads(input_text.split("INPUT_JSON:\n", 1)[1])
        ids = tuple(str(row["ambiguity_pk"]) for row in payload["ambiguities"])
        self.calls.append(ids)
        self.attempts[ids] = self.attempts.get(ids, 0) + 1
        decisions = []
        for row in payload["ambiguities"]:
            decisions.append({
                "ambiguity_pk": row["ambiguity_pk"],
                "judgment": "NO_SAFE_RESOLUTION",
                "selected_candidate_pk": None,
                "current_lecture_support": "NONE",
                "confidence": 0.9,
                "unverified_suggestion": None,
                "reason": "No safe correction.",
            })
        if (
            ids
            and ids[0] == self.omit_once_batch_first_pk
            and self.attempts[ids] == 1
        ):
            decisions = decisions[:-1]
        call_no = len(self.calls)
        return SimpleNamespace(
            output_text=json.dumps({"decisions": decisions}),
            usage={"input_tokens": 100, "output_tokens": 10},
            id=f"req-batch-{call_no}",
        )


def _minimal_semantic_payload(count: int) -> dict:
    return {
        "lecture_id": "TSDA-2026F-20260915-L02",
        "detector_version": "stage77-detector-v4",
        "generator_version_prefix": "stage77-candidates-v4",
        "ambiguities": [
            {
                "ambiguity_pk": f"ambiguity_{idx:02d}",
                "candidates": [{"candidate_pk": f"candidate_{idx:02d}"}],
            }
            for idx in range(count)
        ],
    }


def test_stage73_batched_resolver_retries_only_incomplete_batch_and_reuses_batch_cache(tmp_path: Path):
    responses = _BatchedResponses(omit_once_batch_first_pk="ambiguity_03")
    config = AmbiguityResolutionConfig(
        max_ambiguities_per_request=3,
        validation_retries=1,
    )
    backend = OpenAIAmbiguityResolver(
        config=config,
        cache_dir=tmp_path / "stage73_batched_cache",
        client=SimpleNamespace(responses=responses),
    )
    payload = _minimal_semantic_payload(7)

    first = backend.resolve(
        lecture_id="TSDA-2026F-20260915-L02",
        payload=payload,
    )
    assert len(first.decisions) == 7
    assert first.batch_count == 3
    assert first.provider_call_count == 4  # 3 batches + one strict-validation retry.
    assert first.batch_cache_hit_count == 0
    assert first.cache_hit is False
    assert first.input_tokens == 400
    assert first.output_tokens == 40
    assert len(first.request_ids) == 4
    assert responses.calls == [
        ("ambiguity_00", "ambiguity_01", "ambiguity_02"),
        ("ambiguity_03", "ambiguity_04", "ambiguity_05"),
        ("ambiguity_03", "ambiguity_04", "ambiguity_05"),
        ("ambiguity_06",),
    ]
    assert first.cache_path.exists()

    second = backend.resolve(
        lecture_id="TSDA-2026F-20260915-L02",
        payload=payload,
    )
    assert len(responses.calls) == 4  # All three validated batches came from cache.
    assert len(second.decisions) == 7
    assert second.batch_count == 3
    assert second.provider_call_count == 0
    assert second.batch_cache_hit_count == 3
    assert second.cache_hit is True
    assert second.estimated_cost_usd == 0.0
    assert second.cached_source_estimated_cost_usd is not None


def _add_second_stage73_ambiguity(repo, lecture, segment):
    ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture.lecture_pk,
        segment_pk=segment.segment_pk,
        raw_start_char=0,
        raw_end_char=4,
        raw_text=segment.text[:4],
        ambiguity_type="TECHNICAL_TERM",
        detection_method="DETERMINISTIC_FUZZY_TECHNICAL_TERM",
        detector_version="stage77-detector-v4",
        detection_score=0.95,
    )
    candidate = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="Time Series Regression",
        candidate_source="PRIMARY_RESOURCE",
        generator_version="stage77-candidates-v4:fixture",
        rank=1,
        lexical_score=0.85,
        context_score=0.0,
        final_score=0.95,
        eligible_for_auto_resolution=True,
    )
    return ambiguity, candidate


class _FailSecondBatchResponses:
    def __init__(self, second_ambiguity_pk: str):
        self.second_ambiguity_pk = second_ambiguity_pk
        self.allow_second = False
        self.calls: list[str] = []

    def create(self, **kwargs):
        input_text = kwargs["input"][0]["content"][0]["text"]
        payload = json.loads(input_text.split("INPUT_JSON:\n", 1)[1])
        row = payload["ambiguities"][0]
        ambiguity_pk = str(row["ambiguity_pk"])
        self.calls.append(ambiguity_pk)
        decisions = []
        if ambiguity_pk != self.second_ambiguity_pk or self.allow_second:
            decisions = [{
                "ambiguity_pk": ambiguity_pk,
                "judgment": "SUPPORTED_CORRECTION",
                "selected_candidate_pk": row["candidates"][0]["candidate_pk"],
                "current_lecture_support": "STRONG",
                "confidence": 0.995,
                "unverified_suggestion": None,
                "reason": "Supported by the supplied evidence.",
            }]
        return SimpleNamespace(
            output_text=json.dumps({"decisions": decisions}),
            usage={"input_tokens": 100, "output_tokens": 10},
            id=f"req-partial-{len(self.calls)}",
        )


def test_stage73_failed_later_batch_persists_no_resolution_and_reuses_prior_batch_cache(tmp_path: Path):
    repo, _, lecture, target_segment, first_ambiguity, _, _ = _setup_case(tmp_path)
    second_ambiguity, _ = _add_second_stage73_ambiguity(repo, lecture, target_segment)
    ordered = [
        item for item in repo.list_transcript_ambiguities(lecture.lecture_pk)
        if item.detector_version == "stage77-detector-v4"
    ]
    assert len(ordered) == 2
    first_batch_pk = ordered[0].ambiguity_pk
    failed_batch_pk = ordered[1].ambiguity_pk
    responses = _FailSecondBatchResponses(failed_batch_pk)
    config = AmbiguityResolutionConfig(
        max_ambiguities_per_request=1,
        validation_retries=0,
    )
    processor = _processor(tmp_path, repo, responses, resolution_config=config)

    with pytest.raises(AmbiguityResolutionError, match="batch 2/2 failed strict validation"):
        processor.resolve(lecture_id=lecture.lecture_id)

    # A validated first batch may be cached, but no DB resolution is persisted
    # until every batch has passed strict validation and the full set is merged.
    assert repo.get_current_ambiguity_resolution(first_ambiguity.ambiguity_pk) is None
    assert repo.get_current_ambiguity_resolution(second_ambiguity.ambiguity_pk) is None
    assert responses.calls == [first_batch_pk, failed_batch_pk]

    responses.allow_second = True
    report = processor.resolve(lecture_id=lecture.lecture_id)
    # First batch reuses its validated cache; only the failed second batch calls the provider.
    assert responses.calls == [
        first_batch_pk,
        failed_batch_pk,
        failed_batch_pk,
    ]
    assert report.batch_count == 2
    assert report.batch_cache_hit_count == 1
    assert report.provider_call_count == 1
    assert len(report.decisions) == 2
    assert repo.get_current_ambiguity_resolution(first_ambiguity.ambiguity_pk) is not None
    assert repo.get_current_ambiguity_resolution(second_ambiguity.ambiguity_pk) is not None
