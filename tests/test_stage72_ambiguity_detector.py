from __future__ import annotations

from datetime import date
import json
from pathlib import Path
from types import SimpleNamespace

from lecturevault.config import AmbiguityDetectionConfig, CourseConfig, SemanticRoutingConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.lexicon.router import LexiconRouter
from lecturevault.lexicon.semantic_router import OpenAISemanticLexiconRouter
from lecturevault.transcript.ambiguity import TechnicalAmbiguityDetector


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


def _setup(tmp_path: Path, *, transcript: str, terms: list[dict], unclear_at: float | None = None,
           config: AmbiguityDetectionConfig | None = None,
           semantic_relevance: dict[str, str] | None = None):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    cfg = _course()
    course = repo.ensure_course(cfg)
    lecture, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1, lecture_date=date(2026, 9, 10)
    )
    raw = repo.replace_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
        segments=[{
            "segment_id": "C0001",
            "start_sec": 0.0,
            "end_sec": 60.0,
            "text": transcript,
            "language": "en",
        }],
    )[0]
    if unclear_at is not None:
        repo.create_marker(
            lecture_pk=lecture.lecture_pk,
            timestamp_sec=unclear_at,
            marker_type="UNCLEAR",
        )

    primary = repo.ensure_resource(
        course_pk=course.course_pk,
        resource_type="LECTURE_SLIDE",
        file_path_or_url=str(tmp_path / "primary.pptx"),
        file_name="W2_primary.pptx",
        mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        sha256="a" * 64,
    )
    primary_version = repo.create_resource_version(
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
    primary_block = repo.replace_resource_blocks(
        version_pk=primary_version.version_pk,
        resource_pk=primary.resource_pk,
        blocks=[{
            "block_id": "S0001",
            "ordinal": 1,
            "block_type": "SLIDE",
            "locator": {"slide": 1},
            "text": " | ".join(item.get("definition") or item["canonical_term"] for item in terms if item.get("primary", True)),
            "metadata": {},
        }],
    )[0]
    repo.upsert_lecture_resource_binding(
        lecture_pk=lecture.lecture_pk,
        resource_pk=primary.resource_pk,
        version_pk=primary_version.version_pk,
    )

    other = repo.ensure_resource(
        course_pk=course.course_pk,
        resource_type="LECTURE_SLIDE",
        file_path_or_url=str(tmp_path / "other.pptx"),
        file_name="W9_other.pptx",
        mime_type=None,
        sha256="b" * 64,
    )
    other_version = repo.create_resource_version(
        resource_pk=other.resource_pk,
        sha256="b" * 64,
        preserved_path=None,
        file_size=1,
        parser_name="pptx",
        parser_version="stage5-v1",
        parse_status="PARSED",
        parsed_artifact_path=tmp_path / "other.json",
        warning_count=0,
        indexed_at="now",
    )
    other_block = repo.replace_resource_blocks(
        version_pk=other_version.version_pk,
        resource_pk=other.resource_pk,
        blocks=[{
            "block_id": "S0001",
            "ordinal": 1,
            "block_type": "SLIDE",
            "locator": {"slide": 1},
            "text": "course context",
            "metadata": {},
        }],
    )[0]

    artifact = tmp_path / "lexicon.json"
    artifact.write_text("{}", encoding="utf-8")
    build = repo.upsert_course_lexicon_build(
        course_pk=course.course_pk,
        input_hash="c" * 64,
        extractor_version="stage611-v3",
        artifact_path=artifact,
        term_count=len(terms),
        alias_count=sum(len(item.get("aliases", ())) for item in terms),
        evidence_count=len(terms),
        visual_analysis_count=0,
    )
    payload = []
    for item in terms:
        use_primary = item.get("primary", True)
        resource = primary if use_primary else other
        version = primary_version if use_primary else other_version
        block = primary_block if use_primary else other_block
        definition = item.get("definition") or item["canonical_term"]
        payload.append({
            "canonical_term": item["canonical_term"],
            "normalized_term": item["canonical_term"].lower(),
            "term_type": item.get("term_type", "TECHNICAL_TERM"),
            "score": item.get("score", 10.0),
            "occurrence_count": item.get("occurrence_count", 3),
            "resource_count": item.get("resource_count", 1),
            "visual_support_count": 0,
            "aliases": [
                {"alias": alias, "normalized_alias": alias.lower()}
                for alias in item.get("aliases", ())
            ],
            "evidence": [{
                "source_type": "RESOURCE_BLOCK",
                "resource_pk": resource.resource_pk,
                "version_pk": version.version_pk,
                "block_pk": block.block_pk,
                "resource_type": resource.resource_type,
                "resource_name": resource.file_name,
                "locator": {"slide": 1},
                "matched_text": definition,
                "weight": 3.0,
            }],
        })
    lex_terms = repo.replace_course_lexicon_terms(
        build_pk=build.build_pk,
        course_pk=course.course_pk,
        terms=payload,
    )
    semantic_cache_dir = tmp_path / "semantic_cache"
    semantic_config = SemanticRoutingConfig()
    if semantic_relevance is not None:
        semantic_cache_dir.mkdir(parents=True, exist_ok=True)

        class _FixtureResponses:
            def create(self, **kwargs):
                input_text = kwargs["input"][0]["content"][0]["text"]
                payload = json.loads(input_text.split("INPUT_JSON:\n", 1)[1])
                decisions = []
                for candidate in payload["candidates"]:
                    relevance = semantic_relevance.get(candidate["canonical"], "LOW").upper()
                    decisions.append({
                        "term_pk": candidate["term_pk"],
                        "relevance": relevance,
                        "canonical_term_pk": candidate["term_pk"],
                        "reason": "fixture",
                    })
                return SimpleNamespace(
                    output_text=json.dumps({"decisions": decisions}),
                    usage={"input_tokens": 0, "output_tokens": 0},
                    id="fixture-request",
                )

        fixture_router = OpenAISemanticLexiconRouter(
            config=semantic_config,
            cache_dir=semantic_cache_dir,
            client=SimpleNamespace(responses=_FixtureResponses()),
        )
        LexiconRouter(
            repository=repo,
            course_configs=[cfg],
            semantic_router=fixture_router,
        ).select(
            course_code=cfg.code,
            term=cfg.term,
            lecture_id=lecture.lecture_id,
            limit=(config or AmbiguityDetectionConfig()).candidate_pool_limit,
            semantic=True,
            semantic_strict=True,
        )
    detector = TechnicalAmbiguityDetector(
        repository=repo,
        course_configs=[cfg],
        config=config,
        semantic_config=semantic_config,
        semantic_cache_dir=semantic_cache_dir,
    )
    return repo, course, lecture, raw, lex_terms, detector


def _basic_terms():
    return [
        {"canonical_term": "autocorrelation"},
        {"canonical_term": "correlation"},
        {"canonical_term": "prediction interval"},
        {"canonical_term": "Least Squares"},
        {
            "canonical_term": "Mean Square Error",
            "aliases": ["MSE"],
            "definition": "Mean Square Error (MSE)",
        },
    ]


def test_detects_fuzzy_primary_term_and_preserves_raw(tmp_path: Path):
    repo, _, lecture, raw, _, detector = _setup(
        tmp_path,
        transcript="We estimate the order correlation before forecasting.",
        terms=_basic_terms(),
    )
    before = repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")
    report = detector.detect(lecture_id=lecture.lecture_id)
    after = repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")

    assert report.detected_ambiguity_count == 1
    ambiguity = report.ambiguities[0]
    assert ambiguity.raw_text == "order correlation"
    assert ambiguity.candidates[0].candidate_text == "autocorrelation"
    assert ambiguity.candidates[0].candidate_source == "PRIMARY_RESOURCE"
    assert "PRIMARY_RESOURCE" in ambiguity.candidates[0].evidence_types
    assert [(x.segment_pk, x.text) for x in before] == [(x.segment_pk, x.text) for x in after]
    assert after[0].segment_pk == raw.segment_pk
    assert repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk) is None


def test_exact_known_technical_term_is_not_flagged(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We inspect correlation and autocorrelation separately.",
        terms=_basic_terms(),
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.detected_ambiguity_count == 0


def test_validated_alias_one_edit_is_detected_as_acronym(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We compare models using MSC today.",
        terms=[{
            "canonical_term": "Mean Square Error",
            "aliases": ["MSE"],
            "definition": "Mean Square Error (MSE)",
        }],
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.detected_ambiguity_count == 1
    ambiguity = report.ambiguities[0]
    assert ambiguity.raw_text == "MSC"
    assert ambiguity.ambiguity_type == "ACRONYM"
    assert ambiguity.detection_method == "DETERMINISTIC_ACRONYM_EDIT"
    assert ambiguity.candidates[0].candidate_text == "MSE"
    assert ambiguity.candidates[0].candidate_source == "VALIDATED_ALIAS"
    assert "VALIDATED_ALIAS" in ambiguity.candidates[0].evidence_types


def test_unclear_marker_adds_evidence_but_never_creates_resolution(tmp_path: Path):
    repo, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We estimate the order correlation before forecasting.",
        terms=[{"canonical_term": "autocorrelation"}],
        unclear_at=22.0,
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.unclear_marker_count == 1
    assert report.detected_ambiguity_count == 1
    ambiguity = report.ambiguities[0]
    assert "UNCLEAR_MARKER" in ambiguity.candidates[0].evidence_types
    assert repo.get_current_ambiguity_resolution(ambiguity.ambiguity_pk) is None


def test_detector_rerun_is_idempotent_for_ambiguities_candidates_and_evidence(tmp_path: Path):
    repo, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We estimate the order correlation before forecasting.",
        terms=[{"canonical_term": "autocorrelation"}],
    )
    first = detector.detect(lecture_id=lecture.lecture_id)
    second = detector.detect(lecture_id=lecture.lecture_id)
    assert first.ambiguities[0].ambiguity_pk == second.ambiguities[0].ambiguity_pk
    assert first.ambiguities[0].candidates[0].candidate_pk == second.ambiguities[0].candidates[0].candidate_pk
    stored = repo.list_transcript_ambiguities(lecture.lecture_pk)
    assert len(stored) == 1
    candidates = repo.list_ambiguity_candidates(stored[0].ambiguity_pk)
    assert len(candidates) == 1
    evidence = repo.list_ambiguity_evidence(candidates[0].candidate_pk)
    signatures = {
        (e.evidence_type, e.resource_pk, e.version_pk, e.block_pk, e.transcript_segment_pk, e.marker_pk, e.excerpt)
        for e in evidence
    }
    assert len(evidence) == len(signatures)


def test_course_context_only_term_outside_routed_pool_is_not_a_candidate(tmp_path: Path):
    config = AmbiguityDetectionConfig(candidate_pool_limit=1)
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We mention autoregresion briefly.",
        terms=[
            {"canonical_term": "autocorrelation", "primary": True, "score": 20.0},
            {"canonical_term": "autoregression", "primary": False, "score": 6.0},
        ],
        config=config,
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert all(
        candidate.candidate_text != "autoregression"
        for ambiguity in report.ambiguities
        for candidate in ambiguity.candidates
    )


def test_synthetic_stage72_detection_recall_cases(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript=(
            "We estimate order correlation, compare a prediction internal, "
            "fit least square, and report MSC."
        ),
        terms=_basic_terms(),
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    raw_to_candidates = {
        ambiguity.raw_text: {candidate.candidate_text for candidate in ambiguity.candidates}
        for ambiguity in report.ambiguities
    }
    assert "autocorrelation" in raw_to_candidates["order correlation"]
    assert "prediction interval" in raw_to_candidates["prediction internal"]
    assert "Least Squares" in raw_to_candidates["least square"]
    assert "MSE" in raw_to_candidates["MSC"]
    assert report.detected_ambiguity_count == 4


def test_candidate_count_is_capped_and_verified_only(tmp_path: Path):
    config = AmbiguityDetectionConfig(max_candidates_per_ambiguity=2)
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We use prediction internal.",
        terms=[
            {"canonical_term": "prediction interval"},
            {"canonical_term": "prediction intervals"},
            {"canonical_term": "predictive interval"},
        ],
        config=config,
        semantic_relevance={
            "prediction interval": "HIGH",
            "prediction intervals": "MEDIUM",
            "predictive interval": "MEDIUM",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.detected_ambiguity_count >= 1
    for ambiguity in report.ambiguities:
        assert len(ambiguity.candidates) <= 2
        assert all(candidate.candidate_source != "LLM_UNVERIFIED" for candidate in ambiguity.candidates)
        assert all(candidate.eligible_for_auto_resolution for candidate in ambiguity.candidates)


def test_detector_has_no_semantic_or_stt_runtime_dependency(tmp_path: Path, monkeypatch):
    import lecturevault.lexicon.semantic_router as semantic_module
    import lecturevault.stt.openai_transcribe as stt_module

    def fail(*args, **kwargs):
        raise AssertionError("Stage 7.2 must not call semantic routing or STT")

    monkeypatch.setattr(semantic_module.OpenAISemanticLexiconRouter, "route", fail)
    monkeypatch.setattr(stt_module.OpenAITranscribeBackend, "transcribe", fail, raising=False)
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We estimate the order correlation.",
        terms=[{"canonical_term": "autocorrelation"}],
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.detected_ambiguity_count == 1


def test_stage721_ordinary_words_are_never_acronym_edits(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="Yes, we use this test and add the result.",
        terms=[
            {"canonical_term": "Double Exponential Smoothing", "aliases": ["DES"],
             "definition": "Double Exponential Smoothing (DES)"},
            {"canonical_term": "Triple Exponential Smoothing", "aliases": ["TES"],
             "definition": "Triple Exponential Smoothing (TES)"},
            {"canonical_term": "Mean Square Error", "aliases": ["MSE"],
             "definition": "Mean Square Error (MSE)"},
            {"canonical_term": "Augmented Dickey Fuller", "aliases": ["ADF"],
             "definition": "Augmented Dickey Fuller (ADF)"},
        ],
        semantic_relevance={
            "Double Exponential Smoothing": "HIGH",
            "Triple Exponential Smoothing": "HIGH",
            "Mean Square Error": "HIGH",
            "Augmented Dickey Fuller": "HIGH",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.semantic_cache_used is True
    assert report.detected_ambiguity_count == 0


def test_stage721_known_domain_acronym_is_protected_from_neighbor_rewrite(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We also report MAE for this model.",
        terms=[
            {"canonical_term": "Mean Square Error", "aliases": ["MSE"],
             "definition": "Mean Square Error (MSE)"},
            {"canonical_term": "Mean Absolute Percentage Error", "aliases": ["MAPE"],
             "definition": "Mean Absolute Percentage Error (MAPE)"},
        ],
        semantic_relevance={
            "Mean Square Error": "HIGH",
            "Mean Absolute Percentage Error": "HIGH",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.detected_ambiguity_count == 0


def test_stage721_generic_phrase_expansions_are_blocked(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript=(
            "We inspect the time series and prediction. "
            "It is probably be enough. The same thing is shown with a clear trend."
        ),
        terms=[
            {"canonical_term": "time series"},
            {"canonical_term": "trend"},
            {"canonical_term": "Stock Time Series"},
            {"canonical_term": "Prediction error"},
            {"canonical_term": "Linear Trend Model"},
            {"canonical_term": "Smoothing"},
            {"canonical_term": "Probability"},
        ],
        semantic_relevance={
            "Stock Time Series": "HIGH",
            "Prediction error": "HIGH",
            "Linear Trend Model": "HIGH",
            "Smoothing": "HIGH",
            "Probability": "HIGH",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.detected_ambiguity_count == 0


def test_stage721_morphology_and_grammar_variants_are_not_transcript_corrections(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript=(
            "Predicting the differences, we decompose it and report "
            "mean squared error with residuals."
        ),
        terms=[
            {"canonical_term": "Prediction"},
            {"canonical_term": "difference"},
            {"canonical_term": "decomposition"},
            {"canonical_term": "Mean Square Error"},
            {"canonical_term": "residual"},
        ],
        semantic_relevance={
            "Prediction": "HIGH",
            "difference": "HIGH",
            "decomposition": "HIGH",
            "Mean Square Error": "HIGH",
            "residual": "HIGH",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.detected_ambiguity_count == 0


def test_stage721_realistic_corruptions_survive_precision_guards(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript=(
            "This time series is depression. We use prediction internal, "
            "order correlation, and MSC."
        ),
        terms=[
            {"canonical_term": "time series"},
            {"canonical_term": "correlation"},
            {"canonical_term": "Time Series Regression"},
            {"canonical_term": "prediction interval"},
            {"canonical_term": "autocorrelation"},
            {"canonical_term": "Mean Square Error", "aliases": ["MSE"],
             "definition": "Mean Square Error (MSE)"},
        ],
        semantic_relevance={
            "Time Series Regression": "HIGH",
            "prediction interval": "MEDIUM",
            "autocorrelation": "HIGH",
            "Mean Square Error": "HIGH",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    raw_to_candidates = {
        ambiguity.raw_text: {candidate.candidate_text for candidate in ambiguity.candidates}
        for ambiguity in report.ambiguities
    }
    assert "Time Series Regression" in raw_to_candidates["time series is depression"]
    assert "prediction interval" in raw_to_candidates["prediction internal"]
    assert "autocorrelation" in raw_to_candidates["order correlation"]
    assert "MSE" in raw_to_candidates["MSC"]
    assert report.detected_ambiguity_count == 4
    auto_by_raw = {
        ambiguity.raw_text: ambiguity.candidates[0].eligible_for_auto_resolution
        for ambiguity in report.ambiguities
    }
    assert auto_by_raw["time series is depression"] is True
    assert auto_by_raw["prediction internal"] is True
    assert auto_by_raw["MSC"] is True
    # The fused phrase is retained for semantic review but is deliberately too
    # weak lexically for Stage 7.2.1 auto-resolution eligibility.
    assert auto_by_raw["order correlation"] is False


def test_stage721_semantic_cache_is_admission_gate_not_primary_resource(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="The time series is depression and the ADL test is mentioned.",
        terms=[
            {"canonical_term": "Time Series Regression"},
            {"canonical_term": "Augmented Dickey Fuller", "aliases": ["ADF"],
             "definition": "Augmented Dickey Fuller (ADF)"},
        ],
        semantic_relevance={
            "Time Series Regression": "HIGH",
            "Augmented Dickey Fuller": "LOW",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.admission_policy == "SEMANTIC_CACHE_HIGH_MEDIUM"
    assert report.semantic_cache_used is True
    assert report.candidate_surface_count == 1
    assert report.detected_ambiguity_count == 1
    assert report.ambiguities[0].candidates[0].candidate_text == "Time Series Regression"


def test_stage721_without_semantic_cache_candidates_are_never_auto_eligible(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We estimate the order correlation.",
        terms=[{"canonical_term": "autocorrelation"}],
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.semantic_cache_used is False
    assert report.admission_policy == "DETERMINISTIC_ROUTED_AND_PRIMARY"
    assert report.detected_ambiguity_count == 1
    assert report.ambiguities[0].candidates[0].eligible_for_auto_resolution is False


def test_stage721_semantic_cache_is_invalidated_by_primary_binding_change(tmp_path: Path):
    repo, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We use prediction internal.",
        terms=[{"canonical_term": "prediction interval"}],
        semantic_relevance={"prediction interval": "HIGH"},
    )
    first = detector.detect(lecture_id=lecture.lecture_id)
    assert first.semantic_cache_used is True

    bindings = repo.list_lecture_resource_bindings(lecture.lecture_pk)
    assert len(bindings) == 1
    assert repo.delete_lecture_resource_binding(
        lecture_pk=lecture.lecture_pk,
        resource_pk=bindings[0].resource_pk,
    ) is True

    second = detector.detect(lecture_id=lecture.lecture_id)
    assert second.semantic_cache_used is False
    assert second.admission_policy == "DETERMINISTIC_ROUTED_AND_PRIMARY"
    assert second.candidate_surface_count == 0
    assert second.detected_ambiguity_count == 0


def test_stage722_lab_notebook_false_positives_are_all_blocked(tmp_path: Path):
    """Regression test for the real L01 notebook-enriched false positives.

    The candidate universe legitimately becomes richer when the lab notebook is
    PRIMARY, but normal lecture language must not become a transcript rewrite.
    """
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript=(
            "So that's just residual. "
            "One common use of this time series is depression prediction. "
            "We cannot really tell seasonality or residual just from the eyeball test. "
            "If it's multiplicative, it means the components scale together. "
            "How we decompose a multiplicative time series is different from an additive time series."
        ),
        terms=[
            {"canonical_term": "time series", "resource_count": 2},
            # Intentionally quality-ineligible single word. Stage 7.2.2 must still
            # use its PRIMARY evidence to protect the raw reading.
            {"canonical_term": "depression", "definition": "depression score (PHQ-9)"},
            {"canonical_term": "Time Series Regression", "resource_count": 2},
            {"canonical_term": "residual", "resource_count": 2},
            {"canonical_term": "Residuals", "resource_count": 2},
            {"canonical_term": "Multiplicative Model", "resource_count": 2},
        ],
        semantic_relevance={
            "time series": "HIGH",
            "Time Series Regression": "MEDIUM",
            "residual": "HIGH",
            "Residuals": "HIGH",
            "Multiplicative Model": "HIGH",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.semantic_cache_used is True
    assert report.primary_attested_surface_count >= 6
    assert report.detected_ambiguity_count == 0


def test_stage722_primary_attested_quality_rejected_raw_token_blocks_nearby_candidate(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="This time series is depression prediction using PHQ-9 sensor data.",
        terms=[
            {"canonical_term": "time series", "resource_count": 2},
            {"canonical_term": "depression", "definition": "depression score (PHQ-9)"},
            {"canonical_term": "Time Series Regression", "resource_count": 2},
        ],
        semantic_relevance={
            "time series": "HIGH",
            "Time Series Regression": "MEDIUM",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.detected_ambiguity_count == 0


def test_stage722_boundary_extension_protects_valid_longer_phrase(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We decompose a multiplicative time series before plotting it.",
        terms=[
            {"canonical_term": "time series", "resource_count": 2},
            {"canonical_term": "Multiplicative Model", "resource_count": 2},
        ],
        semantic_relevance={
            "time series": "HIGH",
            "Multiplicative Model": "HIGH",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    assert report.detected_ambiguity_count == 0


def test_stage722_strong_real_corruptions_still_survive_new_guards(tmp_path: Path):
    _, _, lecture, _, _, detector = _setup(
        tmp_path,
        transcript="We use prediction internal, order correlation, and MSC.",
        terms=[
            {"canonical_term": "correlation", "resource_count": 2},
            {"canonical_term": "prediction interval", "resource_count": 2},
            {"canonical_term": "autocorrelation", "resource_count": 2},
            {
                "canonical_term": "Mean Square Error",
                "aliases": ["MSE"],
                "definition": "Mean Square Error (MSE)",
                "resource_count": 2,
            },
        ],
        semantic_relevance={
            "correlation": "HIGH",
            "prediction interval": "MEDIUM",
            "autocorrelation": "HIGH",
            "Mean Square Error": "HIGH",
        },
    )
    report = detector.detect(lecture_id=lecture.lecture_id)
    mapping = {
        ambiguity.raw_text: {candidate.candidate_text for candidate in ambiguity.candidates}
        for ambiguity in report.ambiguities
    }
    assert "prediction interval" in mapping["prediction internal"]
    assert "autocorrelation" in mapping["order correlation"]
    assert "MSE" in mapping["MSC"]
    assert report.detected_ambiguity_count == 3
