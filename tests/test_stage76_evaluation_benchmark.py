from __future__ import annotations

from datetime import date
import json
from pathlib import Path

import pytest

from lecturevault.app import build_parser
from lecturevault.config import CourseConfig
from lecturevault.db.connection import transaction
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.evaluation.benchmark import (
    BENCHMARK_VERSION,
    EVALUATION_REPORT_SCHEMA,
    ERROR_ANALYSIS_VERSION,
    GOLD_REFERENCE_SCHEMA,
    BenchmarkEvaluator,
    BenchmarkIntegrityError,
    BenchmarkService,
)
from lecturevault.evaluation.metrics import METRICS_VERSION, technical_error_events, text_error_metrics
from lecturevault.transcript.canonical import CanonicalTranscriptMaterializer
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
                "text": "We use order correlation and MSE for this model.",
                "language": "en",
            },
            {
                "segment_id": "C0002",
                "start_sec": 30.0,
                "end_sec": 60.0,
                "text": "Seasonality and residual are already correct.",
                "language": "en",
            },
        ],
    )
    review = TranscriptReviewService(repository=repo, detector_version=DETECTOR_VERSION)
    canonical = CanonicalTranscriptMaterializer(
        repository=repo,
        review_service=review,
        output_root=tmp_path / "data" / "transcripts" / "canonical",
        legacy_output_root=tmp_path / "data" / "transcripts" / "golden",
    )
    benchmark = BenchmarkService(
        repository=repo,
        gold_root=tmp_path / "data" / "evaluation" / "gold_reference",
    )
    evaluator = BenchmarkEvaluator(
        repository=repo,
        benchmark_service=benchmark,
        canonical_materializer=canonical,
        detector_version=DETECTOR_VERSION,
        report_root=tmp_path / "data" / "evaluation" / "reports",
    )
    return repo, lecture, segments, review, canonical, benchmark, evaluator


def _add_correct_auto(repo, lecture, segment):
    raw = "order correlation"
    start = segment.text.index(raw)
    ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture.lecture_pk,
        segment_pk=segment.segment_pk,
        raw_start_char=start,
        raw_end_char=start + len(raw),
        raw_text=raw,
        ambiguity_type="TECHNICAL_TERM",
        detection_method="DETERMINISTIC_FUZZY_TECHNICAL_TERM",
        detector_version=DETECTOR_VERSION,
        detection_score=0.99,
    )
    candidate = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="autocorrelation",
        candidate_source="PRIMARY_RESOURCE",
        generator_version=GENERATOR_VERSION,
        rank=1,
        lexical_score=0.95,
        context_score=1.0,
        final_score=0.99,
        eligible_for_auto_resolution=True,
    )
    resolution = repo.create_ambiguity_resolution(
        ambiguity_pk=ambiguity.ambiguity_pk,
        selected_candidate_pk=candidate.candidate_pk,
        resolved_text="autocorrelation",
        resolution_status="AUTO_RESOLVED",
        resolution_method="LLM",
        resolver_version="stage73-resolver-v1:test",
        confidence=0.999,
        auto_resolution_eligible=True,
        reason="fixture",
    )
    return ambiguity, candidate, resolution


def _gold(benchmark: BenchmarkService, sample_pk: str, tmp_path: Path, *, terms=("autocorrelation", "MSE")):
    ref = tmp_path / "reference.txt"
    ref.write_text("We use autocorrelation and MSE for this model.\n", encoding="utf-8")
    return benchmark.set_gold_reference(
        sample_pk=sample_pk,
        reference_file=ref,
        technical_terms=terms,
        annotator="test-human",
        human_verified=True,
    )


def test_stage76_schema_v8_and_cli_contract_exists():
    assert SCHEMA_VERSION == 13
    parser = build_parser()
    add = parser.parse_args([
        "benchmark-add-sample", "--lecture-id", "L01", "--segment-id", "C0001",
        "--sample-kind", "TECHNICAL_DENSE",
    ])
    gold = parser.parse_args([
        "benchmark-set-gold-reference", "--sample-pk", "S", "--reference-file", "r.txt", "--human-verified",
    ])
    evaluate = parser.parse_args(["benchmark-evaluate", "--lecture-id", "L01"])
    assert add.segment_id == "C0001"
    assert gold.human_verified is True
    assert evaluate.lecture_id == "L01"


def test_stage76_add_sample_is_idempotent_and_segment_scoped(tmp_path: Path):
    _, lecture, _, _, _, benchmark, _ = _setup(tmp_path)
    first = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="TECHNICAL_DENSE",
        notes="technical sample",
    )
    second = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="TECHNICAL_DENSE",
        notes="technical sample",
    )
    assert first.sample.sample_pk == second.sample.sample_pk
    assert first.reused is False
    assert second.reused is True
    assert first.start_sec == 0.0 and first.end_sec == 30.0


def test_stage76_reference_template_is_not_gold_and_never_overwrites(tmp_path: Path):
    _, lecture, segments, _, _, benchmark, _ = _setup(tmp_path)
    sample = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="KNOWN_DIFFICULT",
    ).sample
    out = tmp_path / "template.txt"
    path = benchmark.export_reference_template(sample_pk=sample.sample_pk, output_path=out)
    assert path.read_text(encoding="utf-8").strip() == segments[0].text
    with pytest.raises(FileExistsError):
        benchmark.export_reference_template(sample_pk=sample.sample_pk, output_path=out)
    assert benchmark.repository.get_latest_gold_reference_version(sample.sample_pk) is None


def test_stage76_gold_reference_requires_explicit_human_verification(tmp_path: Path):
    _, lecture, _, _, _, benchmark, _ = _setup(tmp_path)
    sample = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="TECHNICAL_DENSE",
    ).sample
    ref = tmp_path / "ref.txt"
    ref.write_text("verified text", encoding="utf-8")
    with pytest.raises(ValueError, match="human-verified"):
        benchmark.set_gold_reference(sample_pk=sample.sample_pk, reference_file=ref)


def test_stage76_gold_reference_is_versioned_immutable_and_idempotent(tmp_path: Path):
    repo, lecture, _, _, _, benchmark, _ = _setup(tmp_path)
    sample = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="TECHNICAL_DENSE",
    ).sample
    v1 = _gold(benchmark, sample.sample_pk, tmp_path)
    v1_again = _gold(benchmark, sample.sample_pk, tmp_path)
    assert v1.gold_reference_pk == v1_again.gold_reference_pk
    assert v1_again.reused is True
    payload = json.loads(Path(v1.artifact_path).read_text(encoding="utf-8"))
    assert payload["schema_version"] == GOLD_REFERENCE_SCHEMA
    assert payload["benchmark_version"] == BENCHMARK_VERSION
    assert payload["human_verified_reference"] is True
    assert payload["technical_terms"] == ["autocorrelation", "MSE"]

    changed = tmp_path / "reference2.txt"
    changed.write_text("We use autocorrelation and mean squared error for this model.\n", encoding="utf-8")
    v2 = benchmark.set_gold_reference(
        sample_pk=sample.sample_pk,
        reference_file=changed,
        technical_terms=["autocorrelation", "mean squared error"],
        human_verified=True,
    )
    assert v2.version_number == 2
    assert Path(v1.artifact_path).is_file()
    assert len(repo.list_gold_reference_versions(sample.sample_pk)) == 2


def test_stage76_metrics_detect_technical_edit_and_basic_wer():
    raw = "We use order correlation and MSE."
    ref = "We use autocorrelation and MSE."
    metric = text_error_metrics(ref, raw)
    assert metric.word_errors >= 1
    assert metric.wer > 0
    events = technical_error_events(raw, ref, ["autocorrelation", "MSE"])
    assert len(events) == 1
    assert events[0].target_terms == ("autocorrelation",)
    assert raw[events[0].raw_start_char:events[0].raw_end_char] == "order correlation"


def test_stage76_evaluation_shows_correct_auto_improves_canonical_and_stage7_metrics(tmp_path: Path):
    repo, lecture, segments, _, canonical, benchmark, evaluator = _setup(tmp_path)
    _add_correct_auto(repo, lecture, segments[0])
    canonical.materialize(lecture_id=lecture.lecture_id)
    sample = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="TECHNICAL_DENSE",
    ).sample
    _gold(benchmark, sample.sample_pk, tmp_path)

    result = evaluator.evaluate(lecture_id=lecture.lecture_id)
    summary = result.summary
    assert result.sample_count == 1
    assert summary["raw"]["wer"] > 0
    assert summary["canonical"]["wer"] == 0
    assert summary["raw"]["technical_term_recall"] == 0.5
    assert summary["canonical"]["technical_term_recall"] == 1.0
    assert summary["stage7"]["detection_precision"] == 1.0
    assert summary["stage7"]["detection_recall"] == 1.0
    assert summary["stage7"]["candidate_top1_recall"] == 1.0
    assert summary["stage7"]["candidate_top3_recall"] == 1.0
    assert summary["stage7"]["auto_resolution_precision"] == 1.0
    assert summary["stage7"]["unsupported_auto_resolution_rate"] == 0.0
    assert summary["stage7"]["correction_coverage"] == 1.0
    assert summary["stage7"]["erroneous_correction_rate"] == 0.0

    report = json.loads(Path(result.report_path).read_text(encoding="utf-8"))
    assert report["schema_version"] == EVALUATION_REPORT_SCHEMA
    assert report["canonical_gold_reference"] is False
    assert report["samples"][0]["gold_reference_pk"]


def test_stage76_identical_evaluation_is_content_addressed_and_reused(tmp_path: Path):
    repo, lecture, segments, _, _, benchmark, evaluator = _setup(tmp_path)
    _add_correct_auto(repo, lecture, segments[0])
    sample = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="TECHNICAL_DENSE",
    ).sample
    _gold(benchmark, sample.sample_pk, tmp_path)
    first = evaluator.evaluate(lecture_id=lecture.lecture_id)
    second = evaluator.evaluate(lecture_id=lecture.lecture_id)
    assert first.evaluation_run_pk == second.evaluation_run_pk
    assert first.report_path == second.report_path
    assert first.sha256 == second.sha256
    assert second.reused is True
    assert len(repo.list_benchmark_evaluation_runs(lecture.lecture_pk)) == 1


def test_stage76_missing_gold_samples_are_reported_but_not_evaluated(tmp_path: Path):
    _, lecture, _, _, _, benchmark, evaluator = _setup(tmp_path)
    s1 = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="TECHNICAL_DENSE",
    ).sample
    benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0002",
        sample_kind="RANDOM",
    )
    _gold(benchmark, s1.sample_pk, tmp_path)
    result = evaluator.evaluate(lecture_id=lecture.lecture_id)
    assert result.sample_count == 1
    assert result.missing_gold_reference_count == 1


def test_stage76_refuses_evaluation_without_any_gold_reference(tmp_path: Path):
    _, lecture, _, _, _, benchmark, evaluator = _setup(tmp_path)
    benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="RANDOM",
    )
    with pytest.raises(ValueError, match="No human-verified Gold Reference"):
        evaluator.evaluate(lecture_id=lecture.lecture_id)


def test_stage76_detects_benchmark_raw_snapshot_tampering(tmp_path: Path):
    repo, lecture, _, _, _, benchmark, _ = _setup(tmp_path)
    sample = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="KNOWN_DIFFICULT",
    ).sample
    with transaction(repo.db_path) as conn:
        conn.execute("UPDATE transcript_segments SET text = ? WHERE segment_pk = ?", ("tampered", sample.segment_pk))
    with pytest.raises(BenchmarkIntegrityError, match="RAW benchmark snapshot changed"):
        benchmark.export_reference_template(sample_pk=sample.sample_pk, output_path=tmp_path / "bad.txt")


def test_stage76_without_manual_technical_labels_keeps_stage7_metrics_not_evaluable(tmp_path: Path):
    repo, lecture, segments, _, _, benchmark, evaluator = _setup(tmp_path)
    _add_correct_auto(repo, lecture, segments[0])
    sample = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="RANDOM",
    ).sample
    _gold(benchmark, sample.sample_pk, tmp_path, terms=())
    result = evaluator.evaluate(lecture_id=lecture.lecture_id)
    stage7 = result.summary["stage7"]
    assert stage7["technical_evaluable_sample_count"] == 0
    assert stage7["detection_precision"] is None
    assert stage7["detection_recall"] is None
    assert stage7["auto_resolution_precision"] is None
    assert stage7["unsupported_auto_resolution_rate"] is None


def test_stage761_cli_contract_exists():
    parser = build_parser()
    args = parser.parse_args([
        "benchmark-show-errors",
        "--lecture-id", "L01",
        "--sample-id", "S1",
        "--context-words", "3",
    ])
    assert args.lecture_id == "L01"
    assert args.sample_id == "S1"
    assert args.context_words == 3


def test_stage761_error_analysis_tracks_fixed_vs_remaining_errors(tmp_path: Path):
    repo, lecture, segments, _, canonical, benchmark, evaluator = _setup(tmp_path)
    _add_correct_auto(repo, lecture, segments[0])
    canonical.materialize(lecture_id=lecture.lecture_id)
    sample = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="TECHNICAL_DENSE",
        sample_id="S1",
    ).sample
    _gold(benchmark, sample.sample_pk, tmp_path)

    result = evaluator.analyze_errors(lecture_id=lecture.lecture_id, sample_id="S1")
    assert result.analysis_version == ERROR_ANALYSIS_VERSION
    assert result.raw_error_count > 0
    assert result.canonical_error_count == 0
    assert result.fixed_error_count == result.raw_error_count
    assert result.remaining_error_count == 0
    assert result.introduced_error_count == 0
    assert result.raw_taxonomy_counts.get("TECHNICAL_TERM", 0) >= 1
    payload = result.to_dict()
    assert payload["gold_reference_human_verified"] is True
    assert payload["schema_version"] == "stage761-error-analysis-v1"


def test_stage761_error_analysis_requires_gold_reference(tmp_path: Path):
    _, lecture, _, _, _, benchmark, evaluator = _setup(tmp_path)
    benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0002",
        sample_kind="RANDOM",
        sample_id="NO-GOLD",
    )
    with pytest.raises(ValueError, match="No human-verified Gold Reference"):
        evaluator.analyze_errors(lecture_id=lecture.lecture_id, sample_id="NO-GOLD")


def test_stage761_error_analysis_context_window_is_bounded(tmp_path: Path):
    _, lecture, _, _, _, benchmark, evaluator = _setup(tmp_path)
    sample = benchmark.add_sample(
        lecture_id=lecture.lecture_id,
        segment_id="C0001",
        sample_kind="KNOWN_DIFFICULT",
        sample_id="S1",
    ).sample
    _gold(benchmark, sample.sample_pk, tmp_path)
    with pytest.raises(ValueError, match="context_words"):
        evaluator.analyze_errors(lecture_id=lecture.lecture_id, sample_id="S1", context_words=21)
