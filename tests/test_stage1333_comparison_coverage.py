from __future__ import annotations

from dataclasses import replace
import importlib.util
import json
from pathlib import Path

import pytest

from lecturevault.qa.backend import BackendCall, GroundedQAError
from lecturevault.qa.comparison import ComparisonRequest, validate_comparison_call
from lecturevault.qa.service import GroundedQAService
from lecturevault.search.retrieval import SearchRetriever
from lecturevault.qa.evidence import GroundedEvidenceSelector


def _load(name: str, filename: str):
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


_stage1332 = _load("_stage1333_stage1332_fixture", "test_stage1332_multihop_retrieval.py")
_stage1331 = _stage1332._stage1331
_stage132 = _stage1332._stage132
_stage131 = _stage1332._stage131
_qa_config = _stage1332._qa_config
FakeQABackend = _stage1332.FakeQABackend


class ComparisonBackend(FakeQABackend):
    def __init__(self):
        super().__init__()
        self.plan_calls = 0
        self.compare_calls = 0

    def plan(self, *, question, lecture_id, seed_catalog):
        self.plan_calls += 1
        assert len(seed_catalog) >= 2
        return BackendCall(
            payload={
                "is_multi_part": False,
                "max_graph_hops": 1,
                "subquestions": [
                    {
                        "kind": "COMPARE_CONCEPTS",
                        "text": question,
                        "anchor_ids": [seed_catalog[0].anchor_id, seed_catalog[1].anchor_id],
                        "operations": [
                            "FETCH_SECTION_EVIDENCE",
                            "EXPAND_GRAPH",
                            "FETCH_RELATION_PROVENANCE",
                            "FETCH_ENDPOINT_EVIDENCE",
                        ],
                        "relation_types": ["CONTRASTS_WITH"],
                    }
                ],
            },
            provider_call_count=1,
            input_tokens=30,
            output_tokens=10,
            estimated_cost_usd=0.0004,
            request_ids=(f"plan-{self.plan_calls}",),
            latency_ms=1,
        )

    def compare(self, *, request):
        self.compare_calls += 1
        return BackendCall(
            payload={
                "variation_class": "DIFFERENT_EMPHASIS",
                "rationale": "Fixture evidence emphasizes different aspects.",
                "sides": [
                    {"side_label": label, "citation_ids": [items[0].citation_id]}
                    for label, items in request.sides
                ],
            },
            provider_call_count=1,
            input_tokens=40,
            output_tokens=12,
            estimated_cost_usd=0.0006,
            request_ids=(f"compare-{self.compare_calls}",),
            latency_ms=1,
        )

    def generate(self, *, question, context, repair_feedback=None):
        self.generate_calls += 1
        assert context.comparisons
        comparison = context.comparisons[0]
        citations = [side_citations[0] for _, side_citations in comparison.sides]
        return BackendCall(
            payload={
                "outcome": "ANSWERED",
                "reason": None,
                "answer_units": [
                    {
                        "text": "The two concepts are presented with different emphases in the supplied lecture evidence.",
                        "citations": citations,
                        "subquestion_ids": [comparison.subquestion_id],
                        "is_comparative": True,
                    }
                ],
            },
            provider_call_count=1,
            input_tokens=100,
            output_tokens=20,
            estimated_cost_usd=0.001,
            request_ids=(f"gen-{self.generate_calls}",),
            latency_ms=1,
        )


class MultiPartBackend(FakeQABackend):
    def __init__(self):
        super().__init__()
        self.plan_calls = 0

    def plan(self, *, question, lecture_id, seed_catalog):
        self.plan_calls += 1
        anchor = seed_catalog[0].anchor_id
        return BackendCall(
            payload={
                "is_multi_part": True,
                "max_graph_hops": 0,
                "subquestions": [
                    {
                        "kind": "DEFINITION",
                        "text": "Define the retrieved concept.",
                        "anchor_ids": [anchor],
                        "operations": ["FETCH_SECTION_EVIDENCE"],
                        "relation_types": [],
                    },
                    {
                        "kind": "EVIDENCE_LOOKUP",
                        "text": "Provide an additional unsupported detail.",
                        "anchor_ids": [anchor],
                        "operations": ["FETCH_SECTION_EVIDENCE"],
                        "relation_types": [],
                    },
                ],
            },
            provider_call_count=1,
            input_tokens=30,
            output_tokens=10,
            estimated_cost_usd=0.0004,
            request_ids=(f"plan-{self.plan_calls}",),
            latency_ms=1,
        )

    def generate(self, *, question, context, repair_feedback=None):
        self.generate_calls += 1
        citation = context.evidence_items[0].citation_id
        return BackendCall(
            payload={
                "outcome": "ANSWERED",
                "reason": None,
                "answer_units": [
                    {
                        "text": context.evidence_items[0].effective_claim_text,
                        "citations": [citation],
                        "subquestion_ids": ["Q001"],
                        "is_comparative": False,
                    }
                ],
            },
            provider_call_count=1,
            input_tokens=100,
            output_tokens=20,
            estimated_cost_usd=0.001,
            request_ids=(f"gen-{self.generate_calls}",),
            latency_ms=1,
        )


def test_stage1333_comparison_validator_requires_evidence_from_every_side(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        query="Stationarity",
        lecture_id=lecture.lecture_id,
    )
    context = GroundedEvidenceSelector(repo, _qa_config()).select(response=response, lecture_id=lecture.lecture_id)
    first = context.evidence_items[0]
    second = replace(first, citation_id="E999", concept_id=first.concept_id + "_OTHER")
    request = ComparisonRequest(
        subquestion_id="Q001",
        scope_type="CONCEPT",
        question="compare",
        sides=((first.concept_id, (first,)), (second.concept_id, (second,))),
    )
    call = BackendCall(
        payload={
            "variation_class": "DIFFERENT_EMPHASIS",
            "rationale": "one side omitted",
            "sides": [{"side_label": first.concept_id, "citation_ids": [first.citation_id]}],
        },
        provider_call_count=1,
        input_tokens=1,
        output_tokens=1,
        estimated_cost_usd=0.0,
        request_ids=("cmp",),
        latency_ms=1,
    )
    with pytest.raises(GroundedQAError, match="omitted required side"):
        validate_comparison_call(request=request, call=call)


def test_stage1333_comparison_is_persisted_bound_and_fully_covered(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = ComparisonBackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    result = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    comparisons = service.store.load_comparisons(result.qa_run_pk)
    assert len(comparisons) == 1
    assert comparisons[0].scope_type == "CONCEPT"
    assert comparisons[0].variation_class == "DIFFERENT_EMPHASIS"
    scope = json.loads(comparisons[0].scope_json)
    assert scope["subquestion_id"] == "Q001"
    assert scope["provider_call_count"] == 1
    bound = service.store.load_comparison_evidence(comparisons[0].qa_comparison_pk)
    assert len({item.side_label for item in bound}) == 2
    assert all(item.citation_id for item in bound)
    metrics = service.store.coverage_metrics(result.qa_run_pk)
    assert metrics.coverage == "COMPLETE"
    assert metrics.subquestion_coverage == pytest.approx(1.0)
    assert metrics.factual_answer_unit_count == 1
    assert metrics.supported_answer_unit_count == 1
    assert metrics.citation_coverage == pytest.approx(1.0)
    assert result.answer_units[0].subquestion_ids == ("Q001",)
    assert backend.plan_calls == backend.compare_calls == backend.generate_calls == backend.verify_calls == 1
    assert result.provider_call_count == 4


def test_stage1333_comparative_unit_must_cite_both_sides(tmp_path: Path):
    class OneSidedAnswerBackend(ComparisonBackend):
        def generate(self, *, question, context, repair_feedback=None):
            self.generate_calls += 1
            assessment = context.comparisons[0]
            return BackendCall(
                payload={
                    "outcome": "ANSWERED",
                    "reason": None,
                    "answer_units": [
                        {
                            "text": "This comparative claim cites only one side.",
                            "citations": [assessment.sides[0][1][0]],
                            "subquestion_ids": [assessment.subquestion_id],
                            "is_comparative": True,
                        }
                    ],
                },
                provider_call_count=1,
                input_tokens=10,
                output_tokens=5,
                estimated_cost_usd=0.0,
                request_ids=("oneside",),
                latency_ms=1,
            )

    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    service = GroundedQAService(repository=repo, config=_qa_config(repair_attempts=0), backend=OneSidedAnswerBackend())
    with pytest.raises(GroundedQAError, match="omitted evidence for side"):
        service.ask(
            search_corpus_run_pk=corpus.search_corpus_run_pk,
            question="Compare stationarity and its related concept",
            lecture_id=lecture.lecture_id,
        )
    run = service.store.list_runs(limit=1)[0]
    assert run.status == "FAILED"
    assert run.error_code == "GROUNDED_QA_FAILED"


def test_stage1333_multi_part_coverage_can_be_partial_and_names_uncovered_subquestion(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = MultiPartBackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    result = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Define stationarity; then provide an additional detail?",
        lecture_id=lecture.lecture_id,
    )
    subquestions = service.store.load_subquestions(result.qa_run_pk)
    assert [item.coverage_state for item in subquestions] == ["COMPLETE", "NONE"]
    metrics = service.store.coverage_metrics(result.qa_run_pk)
    assert metrics.coverage == "PARTIAL"
    assert metrics.covered_subquestion_count == 1
    assert metrics.subquestion_coverage == pytest.approx(0.5)
    assert "Q002" in result.answer_text
    assert result.answer_units[0].subquestion_ids == ("Q001",)


def test_stage1333_reuse_clones_comparison_evidence_coverage_and_answer_bindings(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = ComparisonBackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    kwargs = dict(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    first = service.ask(**kwargs)
    second = service.ask(**kwargs)
    assert second.reused is True
    assert second.reused_from_qa_run_pk == first.qa_run_pk
    assert second.provider_call_count == 0
    assert backend.plan_calls == backend.compare_calls == backend.generate_calls == backend.verify_calls == 1
    first_comparisons = service.store.load_comparisons(first.qa_run_pk)
    second_comparisons = service.store.load_comparisons(second.qa_run_pk)
    assert len(first_comparisons) == len(second_comparisons) == 1
    assert first_comparisons[0].variation_class == second_comparisons[0].variation_class
    first_scope = json.loads(first_comparisons[0].scope_json)
    second_scope = json.loads(second_comparisons[0].scope_json)
    assert second_scope["provider_call_count"] == 0
    assert first_scope["subquestion_id"] == second_scope["subquestion_id"]
    first_ev = service.store.load_comparison_evidence(first_comparisons[0].qa_comparison_pk)
    second_ev = service.store.load_comparison_evidence(second_comparisons[0].qa_comparison_pk)
    assert [(x.side_label, x.citation_id) for x in first_ev] == [(x.side_label, x.citation_id) for x in second_ev]
    assert service.store.coverage_metrics(first.qa_run_pk) == service.store.coverage_metrics(second.qa_run_pk)
    assert second.answer_units[0].subquestion_ids == first.answer_units[0].subquestion_ids == ("Q001",)


def test_stage1333_invalid_comparison_persists_failed_run_and_provider_usage(tmp_path: Path):
    class InvalidComparisonBackend(ComparisonBackend):
        def compare(self, *, request):
            self.compare_calls += 1
            return BackendCall(
                payload={
                    "variation_class": "DIFFERENT_EMPHASIS",
                    "rationale": "invalid fixture omits one required side",
                    "sides": [
                        {
                            "side_label": request.sides[0][0],
                            "citation_ids": [request.sides[0][1][0].citation_id],
                        }
                    ],
                },
                provider_call_count=1,
                input_tokens=40,
                output_tokens=12,
                estimated_cost_usd=0.0006,
                request_ids=("compare-invalid",),
                latency_ms=1,
            )

    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = InvalidComparisonBackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    with pytest.raises(GroundedQAError, match="omitted required side"):
        service.ask(
            search_corpus_run_pk=corpus.search_corpus_run_pk,
            question="Compare stationarity and its related concept",
            lecture_id=lecture.lecture_id,
        )
    run = service.store.list_runs(limit=1)[0]
    assert run.status == "FAILED"
    assert run.error_code == "COMPARISON_ANALYSIS_FAILED"
    assert run.provider_call_count == 2  # planner + comparison analyzer
    assert run.input_tokens == 70
    assert run.output_tokens == 22
    assert run.estimated_cost_usd == pytest.approx(0.001)
    assert backend.generate_calls == backend.verify_calls == 0


def test_stage1333_compare_subquestion_cannot_bypass_two_side_check_with_false_flag(tmp_path: Path):
    class FalseFlagOneSidedBackend(ComparisonBackend):
        def generate(self, *, question, context, repair_feedback=None):
            self.generate_calls += 1
            assessment = context.comparisons[0]
            return BackendCall(
                payload={
                    "outcome": "ANSWERED",
                    "reason": None,
                    "answer_units": [
                        {
                            "text": "This unit is bound to a comparison but cites only one side.",
                            "citations": [assessment.sides[0][1][0]],
                            "subquestion_ids": [assessment.subquestion_id],
                            "is_comparative": False,
                        }
                    ],
                },
                provider_call_count=1,
                input_tokens=10,
                output_tokens=5,
                estimated_cost_usd=0.0,
                request_ids=("false-flag",),
                latency_ms=1,
            )

    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    service = GroundedQAService(
        repository=repo,
        config=_qa_config(repair_attempts=0),
        backend=FalseFlagOneSidedBackend(),
    )
    with pytest.raises(GroundedQAError, match="omitted evidence for side"):
        service.ask(
            search_corpus_run_pk=corpus.search_corpus_run_pk,
            question="Compare stationarity and its related concept",
            lecture_id=lecture.lecture_id,
        )


def test_stage1333_reconstructed_comparison_unit_remains_comparative(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = ComparisonBackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    result = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    loaded = service.store.load_result(result.qa_run_pk)
    assert loaded.answer_units[0].is_comparative is True
    reused = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    assert reused.answer_units[0].is_comparative is True


def test_stage1333_unresolved_conflict_is_comparison_metadata_not_hold(tmp_path: Path):
    class ConflictBackend(ComparisonBackend):
        def compare(self, *, request):
            self.compare_calls += 1
            return BackendCall(
                payload={
                    "variation_class": "UNRESOLVED_CONFLICT",
                    "rationale": "The supplied sides materially disagree and the fixture provides no adjudication.",
                    "sides": [
                        {"side_label": label, "citation_ids": [items[0].citation_id]}
                        for label, items in request.sides
                    ],
                },
                provider_call_count=1,
                input_tokens=40,
                output_tokens=12,
                estimated_cost_usd=0.0006,
                request_ids=(f"compare-{self.compare_calls}",),
                latency_ms=1,
            )

    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=ConflictBackend())
    result = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    assert result.outcome == "ANSWERED"
    comparison = service.store.load_comparisons(result.qa_run_pk)[0]
    assert comparison.variation_class == "UNRESOLVED_CONFLICT"
    assert service.store.coverage_metrics(result.qa_run_pk).coverage == "COMPLETE"
