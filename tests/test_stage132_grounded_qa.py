from __future__ import annotations

import importlib.util
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from lecturevault.config import GroundedQAConfig
from lecturevault.app import build_parser
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.knowledge_graph import ConceptGraphBuilder
from lecturevault.qa.backend import BackendCall, GroundedQAError
from lecturevault.qa.evidence import GroundedEvidenceSelector, PACKER_VERSION, SELECTOR_VERSION
from lecturevault.qa.models import AnswerUnit
from lecturevault.qa.service import CONTRACT_VERSION, GroundedQAService
from lecturevault.qa.store import GroundedQAStore
from lecturevault.search.corpus import SearchCorpusBuilder
from lecturevault.search.retrieval import SearchRetriever
from lecturevault.verification.resolution import VerificationResolutionPlanner, TargetedResolutionReverifier
from lecturevault.verification.semantic import (
    ConceptVerificationBackendResult,
    ConceptVerificationCandidate,
    IndependentSemanticVerificationProcessor,
    VerificationDecision,
)


def _load(name: str, filename: str):
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


_stage131 = _load("_stage132_stage131_fixture", "test_stage131_retrieval.py")
_stage102 = _load("_stage132_stage102_fixture", "test_stage102_semantic_verification.py")
_stage112 = _load("_stage132_stage112_fixture", "test_stage112_concept_knowledge_graph.py")
_completed_note_fixture = _stage102._completed_note_fixture
_add_primary = _stage102._add_primary
_verification_config = _stage102._config
FakeVerifier = _stage102.FakeVerifier
FakeRelationBackend = _stage112.FakeRelationBackend
_complete_pipeline_with_graph = _stage131._complete_pipeline_with_graph


def _qa_config(**kwargs) -> GroundedQAConfig:
    base = dict(
        provider="fake",
        model="fake-grounded-qa",
        reasoning_effort="medium",
        retrieval_limit=8,
        max_evidence_items=24,
        evidence_excerpt_chars=900,
        max_context_chars=24000,
        repair_attempts=1,
    )
    base.update(kwargs)
    return GroundedQAConfig(**base)


class FakeQABackend:
    def __init__(self, *, verifier_supported: bool = True):
        self.generate_calls = 0
        self.verify_calls = 0
        self.verifier_supported = verifier_supported

    def generate(self, *, question, context, repair_feedback=None):
        self.generate_calls += 1
        citation = context.evidence_items[0].citation_id
        return BackendCall(
            payload={
                "outcome": "ANSWERED",
                "reason": None,
                "answer_units": [{"text": context.evidence_items[0].effective_claim_text, "citations": [citation]}],
            },
            provider_call_count=1,
            input_tokens=100,
            output_tokens=20,
            estimated_cost_usd=0.001,
            request_ids=(f"gen-{self.generate_calls}",),
            latency_ms=1,
        )

    def verify(self, *, units, context):
        self.verify_calls += 1
        verdict = "SUPPORTED" if self.verifier_supported else "UNSUPPORTED"
        return BackendCall(
            payload={
                "units": [
                    {"position": i, "verdict": verdict, "rationale": "fixture grounding check"}
                    for i, _ in enumerate(units, start=1)
                ]
            },
            provider_call_count=1,
            input_tokens=50,
            output_tokens=10,
            estimated_cost_usd=0.0005,
            request_ids=(f"verify-{self.verify_calls}",),
            latency_ms=1,
        )


class ClaimPartialVerifier(FakeVerifier):
    def __init__(self, root: Path, *, partial_concept: str):
        super().__init__(root)
        self.partial_concept = partial_concept

    def verify(self, *, lecture_id, concept):
        base = super().verify(lecture_id=lecture_id, concept=concept)
        if concept.concept_id != self.partial_concept or not concept.claims:
            return base
        first = concept.claims[0].claim_id
        decisions = tuple(
            VerificationDecision(
                d.target_id,
                "PARTIALLY_SUPPORTED" if d.target_id == first else d.verdict,
                "Synthetic claim wording mismatch" if d.target_id == first else d.rationale,
            )
            for d in base.candidate.claim_verifications
        )
        candidate = ConceptVerificationCandidate(
            claim_verifications=decisions,
            summary_verifications=base.candidate.summary_verifications,
            translation_verifications=base.candidate.translation_verifications,
            ai_enrichment_verifications=base.candidate.ai_enrichment_verifications,
            resource_consistency=base.candidate.resource_consistency,
        )
        return ConceptVerificationBackendResult(
            candidate=candidate,
            model=base.model,
            prompt_version=base.prompt_version,
            cache_key=base.cache_key,
            cache_path=base.cache_path,
            cache_hit=base.cache_hit,
            request_ids=base.request_ids,
            provider_call_count=base.provider_call_count,
            repair_call_count=base.repair_call_count,
            input_tokens=base.input_tokens,
            output_tokens=base.output_tokens,
            estimated_cost_usd=base.estimated_cost_usd,
        )


def _build_graph_from_resolution(tmp_path: Path, repo, lecture, plan, report):
    graph = ConceptGraphBuilder(
        repository=repo,
        config=_stage112.ConceptGraphConfig(model="fake"),
        backend=FakeRelationBackend(with_relation=False),
        output_root=tmp_path / "concept_graph",
        cache_root=tmp_path / "graph_cache",
    ).build(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    _complete_pipeline_with_graph(repo, lecture, graph.graph_run_pk)
    corpus, _ = SearchCorpusBuilder(repo).build(course_code="TSDA", term="2026F")
    return graph, corpus


def test_stage132_schema_v20_adds_grounded_qa_history_tables(tmp_path: Path):
    repo, *_ = _stage131._corpus(tmp_path, with_relation=False)
    assert SCHEMA_VERSION == 20
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "20"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"grounded_qa_runs", "grounded_qa_evidence", "grounded_qa_answer_units"} <= tables


def test_stage132_v19_to_v20_upgrade_is_additive_and_preserves_search_corpus(tmp_path: Path):
    repo, lecture, _, _, graph, corpus = _stage131._corpus(tmp_path, with_relation=True)
    with sqlite3.connect(repo.db_path) as conn:
        before = conn.execute(
            """SELECT search_corpus_run_pk, lecture_pk, graph_run_pk, resolution_run_pk,
                      resolved_note_run_pk, verification_run_pk, graph_artifact_sha256
               FROM search_corpus_memberships WHERE search_corpus_run_pk=?""",
            (corpus.search_corpus_run_pk,),
        ).fetchall()
        conn.execute("DROP TABLE grounded_qa_answer_units")
        conn.execute("DROP TABLE grounded_qa_evidence")
        conn.execute("DROP TABLE grounded_qa_runs")
        conn.execute("UPDATE schema_meta SET value='19' WHERE key='schema_version'")
        conn.commit()

    # Stage 13.1 retrieval remains usable before the explicit write-capable migration.
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        query="Stationarity",
        lecture_id=lecture.lecture_id,
    )
    assert response.hits and response.hits[0].graph_run_pk == graph.graph_run_pk
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "19"

    initialize_database(repo.db_path)
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "20"
        after = conn.execute(
            """SELECT search_corpus_run_pk, lecture_pk, graph_run_pk, resolution_run_pk,
                      resolved_note_run_pk, verification_run_pk, graph_artifact_sha256
               FROM search_corpus_memberships WHERE search_corpus_run_pk=?""",
            (corpus.search_corpus_run_pk,),
        ).fetchall()
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert after == before
    assert {"grounded_qa_runs", "grounded_qa_evidence", "grounded_qa_answer_units"} <= tables


def test_stage132_answer_is_exactly_cited_and_separately_grounding_verified(tmp_path: Path):
    repo, lecture, _, _, graph, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = FakeQABackend()
    result = GroundedQAService(repository=repo, config=_qa_config(), backend=backend).ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="What is stationarity?",
        lecture_id=lecture.lecture_id,
    )
    assert result.outcome == "ANSWERED"
    assert result.answer_units and result.answer_units[0].citations
    assert result.answer_units[0].grounding_verdict == "SUPPORTED"
    assert result.answer_units[0].grounding_rationale == "fixture grounding check"
    assert backend.generate_calls == 1 and backend.verify_calls == 1
    assert result.provider_call_count == 2
    by_id = {x.citation_id: x for x in result.evidence_items}
    cited = by_id[result.answer_units[0].citations[0]]
    assert cited.graph_run_pk == graph.graph_run_pk
    assert cited.claim_pk and cited.evidence_pk
    assert cited.evidence_role == "CLAIM_SUPPORT"
    with sqlite3.connect(repo.db_path) as conn:
        ev = conn.execute(
            "SELECT claim_pk, evidence_pk, graph_run_pk FROM grounded_qa_evidence WHERE qa_run_pk=? AND citation_id=?",
            (result.qa_run_pk, cited.citation_id),
        ).fetchone()
        unit = conn.execute(
            "SELECT grounding_verdict, grounding_rationale FROM grounded_qa_answer_units WHERE qa_run_pk=? AND position=1",
            (result.qa_run_pk,),
        ).fetchone()
    assert ev == (cited.claim_pk, cited.evidence_pk, graph.graph_run_pk)
    assert unit == ("SUPPORTED", "fixture grounding check")
    historical = GroundedQAStore(repo.db_path).load_result(result.qa_run_pk)
    assert historical.evidence_items == result.evidence_items
    assert historical.answer_units == result.answer_units


def test_stage132_held_and_abstained_are_provider_free_and_not_filled_with_general_knowledge(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=False)
    backend = FakeQABackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)

    held = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Trend",
        lecture_id=lecture.lecture_id,
    )
    assert held.outcome == "HELD"
    assert held.answer_units == ()
    assert held.provider_call_count == 0

    abstained = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="qzjxv completely absent topic",
        lecture_id=lecture.lecture_id,
    )
    assert abstained.outcome == "ABSTAINED"
    assert abstained.answer_units == ()
    assert abstained.provider_call_count == 0
    assert backend.generate_calls == backend.verify_calls == 0


def test_stage132_reuse_creates_new_history_row_without_provider_calls(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = FakeQABackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    first = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Stationarity",
        lecture_id=lecture.lecture_id,
    )
    second = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Stationarity",
        lecture_id=lecture.lecture_id,
    )
    assert second.qa_run_pk != first.qa_run_pk
    assert second.reused is True
    assert second.reused_from_qa_run_pk == first.qa_run_pk
    assert second.answer_text == first.answer_text
    assert second.provider_call_count == 0
    assert backend.generate_calls == 1 and backend.verify_calls == 1
    with sqlite3.connect(repo.db_path) as conn:
        rows = conn.execute("SELECT status, reused_from_qa_run_pk FROM grounded_qa_runs ORDER BY created_at, rowid").fetchall()
    assert len(rows) == 2
    assert rows[1] == ("COMPLETED", first.qa_run_pk)
    with pytest.raises(RuntimeError, match="already terminal"):
        service.store.fail_run(first.qa_run_pk, error_code="SHOULD_NOT_MUTATE", error_message="immutable")


def test_stage132_final_resolution_warning_overrides_stale_search_hold_channel(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    source = IndependentSemanticVerificationProcessor(
        repository=repo,
        config=_verification_config(),
        backend=FakeVerifier(tmp_path / "cache-source", resource_verdicts={"ACADEMIC_TREND": "PARTIALLY_SUPPORTED"}),
        output_root=tmp_path / "verification",
    ).verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    plan = VerificationResolutionPlanner(repository=repo, output_root=tmp_path / "resolution").plan(
        source_verification_run_pk=source.verification_run_pk
    )
    resource = next(r for r in repo.list_verification_resolutions(plan.resolution_run_pk) if r.action == "KEEP_HOLD")
    repo.set_verification_resolution(
        resolution_pk=resource.resolution_pk,
        action="ACCEPT_RESOURCE_CONFLICT",
        approval_state="APPLIED",
    )
    report = TargetedResolutionReverifier(
        repository=repo,
        config=_verification_config(),
        backend=FakeVerifier(tmp_path / "cache-target"),
        verification_output_root=tmp_path / "verification",
        note_output_root=tmp_path / "notes" / "drafts",
        resolution_output_root=tmp_path / "verification_resolution",
    ).run(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    assert report.final_status == "READY_WITH_WARNINGS"
    _, corpus = _build_graph_from_resolution(tmp_path, repo, lecture, plan, report)
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=corpus.search_corpus_run_pk, query="Trend", lecture_id=lecture.lecture_id
    )
    trend = response.hits[0]
    assert trend.channel == "ACADEMIC_HELD"  # publication gate is intentionally stricter/stale here
    context = GroundedEvidenceSelector(repo, _qa_config()).select(response=response)
    assert not context.held_sections
    assert context.evidence_items
    assert all(x.accepted_warning for x in context.evidence_items if x.section_pk == trend.section_pk)


def test_stage132_context_hash_covers_actual_prompt_lecture_filter(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        query="Stationarity",
        lecture_id=lecture.lecture_id,
    )
    context = GroundedEvidenceSelector(repo, _qa_config()).select(
        response=response,
        lecture_id=lecture.lecture_id,
    )
    payload = context.prompt_payload()
    assert payload["lecture_filter"] == lecture.lecture_id
    material = {
        **payload,
        "selector_version": SELECTOR_VERSION,
        "packer_version": PACKER_VERSION,
    }
    expected = hashlib.sha256(
        json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert context.context_hash == expected


def test_stage132_relation_citation_uses_supporting_claim_section_provenance(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        query="Stationarity",
        lecture_id=lecture.lecture_id,
    )
    context = GroundedEvidenceSelector(repo, _qa_config()).select(response=response)
    relation = next(x for x in context.evidence_items if x.item_type == "RELATION")
    member = repo.list_search_corpus_memberships(corpus.search_corpus_run_pk)[0]
    with sqlite3.connect(repo.db_path) as conn:
        expected = conn.execute(
            """SELECT s.section_pk
               FROM note_concept_sections s
               JOIN concept_group_memberships gm ON gm.concept_pk=s.concept_pk
               WHERE s.note_run_pk=? AND gm.claim_pk=?""",
            (member.resolved_note_run_pk, relation.claim_pk),
        ).fetchone()[0]
    assert relation.section_pk == expected


def test_stage132_applied_claim_revision_is_used_without_mutating_atomic_claim(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    source = IndependentSemanticVerificationProcessor(
        repository=repo,
        config=_verification_config(),
        backend=ClaimPartialVerifier(tmp_path / "cache-source", partial_concept="ACADEMIC_STATIONARITY"),
        output_root=tmp_path / "verification",
    ).verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    plan = VerificationResolutionPlanner(repository=repo, output_root=tmp_path / "resolution").plan(
        source_verification_run_pk=source.verification_run_pk
    )
    resolution = next(r for r in repo.list_verification_resolutions(plan.resolution_run_pk) if r.action == "REVISE_CLAIM_TO_EVIDENCE")
    with sqlite3.connect(repo.db_path) as conn:
        claim_pk = conn.execute("SELECT target_pk FROM verification_results WHERE result_pk=?", (resolution.result_pk,)).fetchone()[0]
        original = conn.execute("SELECT claim_text FROM atomic_claims WHERE claim_pk=?", (claim_pk,)).fetchone()[0]
        evidence_text = conn.execute(
            "SELECT excerpt FROM claim_evidence_spans WHERE claim_pk=? AND evidence_role='CLAIM_SUPPORT' ORDER BY created_at LIMIT 1",
            (claim_pk,),
        ).fetchone()[0]
    replacement = evidence_text.strip()
    assert replacement and replacement != ""
    repo.set_verification_resolution(
        resolution_pk=resolution.resolution_pk,
        approval_state="APPLIED",
        replacement_text=replacement,
    )
    report = TargetedResolutionReverifier(
        repository=repo,
        config=_verification_config(),
        backend=FakeVerifier(tmp_path / "cache-target"),
        verification_output_root=tmp_path / "verification",
        note_output_root=tmp_path / "notes" / "drafts",
        resolution_output_root=tmp_path / "verification_resolution",
    ).run(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    _, corpus = _build_graph_from_resolution(tmp_path, repo, lecture, plan, report)
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=corpus.search_corpus_run_pk, query="Stationarity", lecture_id=lecture.lecture_id
    )
    context = GroundedEvidenceSelector(repo, _qa_config()).select(response=response)
    revised = next(x for x in context.evidence_items if x.claim_pk == claim_pk)
    assert revised.original_claim_text == original
    assert revised.effective_claim_text == replacement
    assert revised.override_pk is not None
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT claim_text FROM atomic_claims WHERE claim_pk=?", (claim_pk,)).fetchone()[0] == original


def test_stage132_grounding_failure_is_failed_run_not_abstention(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=False)
    backend = FakeQABackend(verifier_supported=False)
    service = GroundedQAService(repository=repo, config=_qa_config(repair_attempts=0), backend=backend)
    with pytest.raises(GroundedQAError, match="Grounding verification failed"):
        service.ask(
            search_corpus_run_pk=corpus.search_corpus_run_pk,
            question="Stationarity",
            lecture_id=lecture.lecture_id,
        )
    with sqlite3.connect(repo.db_path) as conn:
        row = conn.execute(
            """SELECT status, outcome, error_code, provider_call_count, input_tokens, output_tokens,
                      estimated_cost_usd, request_ids_json
               FROM grounded_qa_runs ORDER BY created_at DESC, rowid DESC LIMIT 1"""
        ).fetchone()
    assert row[:6] == ("FAILED", None, "GROUNDED_QA_FAILED", 2, 150, 30)
    assert row[6] == pytest.approx(0.0015)
    assert json.loads(row[7]) == ["gen-1", "verify-1"]


def test_stage132_cli_contract_exposes_ask_and_read_only_history_commands():
    parser = build_parser()
    ask = parser.parse_args(["ask", "--search-corpus-run-pk", "searchcorpus_x", "--question", "What is a residual?"])
    listed = parser.parse_args(["list-qa-runs", "--course", "TSDA", "--term", "2026F"])
    shown = parser.parse_args(["show-qa-run", "--qa-run-pk", "qarun_x"])
    assert ask.question == "What is a residual?"
    assert listed.limit == 50
    assert shown.qa_run_pk == "qarun_x"


def test_stage132_contract_version_frozen():
    assert CONTRACT_VERSION == "stage132-grounded-qa-v1"
