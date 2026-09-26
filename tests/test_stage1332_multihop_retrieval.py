from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sqlite3

from lecturevault.db.repository import new_pk, utc_now_iso
from lecturevault.qa.backend import BackendCall
from lecturevault.qa.service import GroundedQAService
from lecturevault.qa.store import GroundedQAStore


def _load(name: str, filename: str):
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


_stage1331 = _load("_stage1332_stage1331_fixture", "test_stage1331_query_planning.py")
_stage132 = _stage1331._stage132
_stage131 = _stage1331._stage131
_qa_config = _stage1331._qa_config
FakeQABackend = _stage1331.FakeQABackend


class MultiHopBackend(FakeQABackend):
    def __init__(self):
        super().__init__()
        self.plan_calls = 0

    def plan(self, *, question, lecture_id, seed_catalog):
        self.plan_calls += 1
        return BackendCall(
            payload={
                "is_multi_part": False,
                "max_graph_hops": 1,
                "subquestions": [
                    {
                        "kind": "RELATION",
                        "text": question,
                        "anchor_ids": [seed_catalog[0].anchor_id],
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


def _run(tmp_path: Path):
    repo, lecture, _, _, graph, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = MultiHopBackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    result = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    return repo, lecture, graph, corpus, backend, service, result


def test_stage1332_multihop_executor_persists_validated_relation_and_endpoint_steps(tmp_path: Path):
    repo, lecture, graph, _, backend, service, result = _run(tmp_path)
    assert result.outcome == "ANSWERED"
    assert backend.plan_calls == 1

    relation = repo.list_knowledge_relations(graph.graph_run_pk)[0]
    steps = service.store.load_retrieval_steps(result.qa_run_pk)
    assert steps
    operations = [step.operation_type for step in steps]
    assert "FETCH_SECTION_EVIDENCE" in operations
    assert "EXPAND_GRAPH" in operations
    assert "FETCH_RELATION_PROVENANCE" in operations
    assert "FETCH_ENDPOINT_EVIDENCE" in operations

    expand = next(step for step in steps if step.operation_type == "EXPAND_GRAPH")
    assert expand.hop_depth == 1
    assert expand.graph_run_pk == graph.graph_run_pk
    payload = json.loads(expand.result_json)
    assert payload["edges"]
    assert {edge["relation_pk"] for edge in payload["edges"]} == {relation.relation_pk}
    assert payload["endpoint_section_pks"]

    provenance = next(step for step in steps if step.operation_type == "FETCH_RELATION_PROVENANCE")
    provenance_payload = json.loads(provenance.result_json)
    assert {edge["relation_pk"] for edge in provenance_payload["relations"]} == {relation.relation_pk}
    assert all(edge["relation_evidence_pks"] for edge in provenance_payload["relations"])

    subquestions = service.store.load_subquestions(result.qa_run_pk)
    assert len(subquestions) == 1
    assert subquestions[0].status == "EXECUTED"

    relation_items = [item for item in service.store.load_evidence(result.qa_run_pk) if item.item_type == "RELATION"]
    assert relation_items
    assert {item.relation_pk for item in relation_items} == {relation.relation_pk}
    assert all(item.graph_run_pk == graph.graph_run_pk for item in relation_items)
    assert all(item.lecture_id == lecture.lecture_id for item in relation_items)


def test_stage1332_graph_run_isolation_excludes_stale_relation_even_with_valid_evidence(tmp_path: Path):
    repo, lecture, _, _, graph, corpus = _stage131._corpus(tmp_path, with_relation=True)
    current_relation = repo.list_knowledge_relations(graph.graph_run_pk)[0]

    with sqlite3.connect(repo.db_path) as conn:
        conn.row_factory = sqlite3.Row
        graph_row = conn.execute(
            "SELECT * FROM concept_graph_runs WHERE graph_run_pk=?", (graph.graph_run_pk,)
        ).fetchone()
        assert graph_row is not None
        stale_graph_pk = new_pk("graph")
        graph_data = dict(graph_row)
        graph_data["graph_run_pk"] = stale_graph_pk
        graph_data["input_hash"] = "f" * 64
        graph_data["created_at"] = utc_now_iso()
        graph_data["completed_at"] = utc_now_iso()
        cols = list(graph_data)
        conn.execute(
            f"INSERT INTO concept_graph_runs({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})",
            tuple(graph_data[c] for c in cols),
        )

        stale_relation_pk = new_pk("knowledgeedge")
        conn.execute(
            """INSERT INTO knowledge_relations(
                   relation_pk, graph_run_pk, source_knowledge_concept_pk, relation_type,
                   target_knowledge_concept_pk, rationale, created_at
               ) VALUES (?, ?, ?, 'USED_FOR', ?, ?, ?)""",
            (
                stale_relation_pk,
                stale_graph_pk,
                current_relation.source_knowledge_concept_pk,
                current_relation.target_knowledge_concept_pk,
                "stale relation that must never escape graph-run isolation",
                utc_now_iso(),
            ),
        )
        evidence = conn.execute(
            "SELECT claim_pk, evidence_pk FROM knowledge_relation_evidence WHERE relation_pk=? LIMIT 1",
            (current_relation.relation_pk,),
        ).fetchone()
        assert evidence is not None
        conn.execute(
            """INSERT INTO knowledge_relation_evidence(
                   relation_evidence_pk, relation_pk, claim_pk, evidence_pk, created_at
               ) VALUES (?, ?, ?, ?, ?)""",
            (new_pk("relationevidence"), stale_relation_pk, evidence["claim_pk"], evidence["evidence_pk"], utc_now_iso()),
        )
        conn.commit()

    backend = MultiHopBackend()
    result = GroundedQAService(repository=repo, config=_qa_config(), backend=backend).ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    steps = GroundedQAStore(repo.db_path).load_retrieval_steps(result.qa_run_pk)
    serialized = "\n".join(step.result_json for step in steps)
    assert current_relation.relation_pk in serialized
    assert stale_relation_pk not in serialized
    assert stale_graph_pk not in serialized


def test_stage1332_relation_requires_supported_claim_and_exact_claim_support_evidence(tmp_path: Path):
    repo, lecture, _, _, graph, corpus = _stage131._corpus(tmp_path, with_relation=True)
    relation = repo.list_knowledge_relations(graph.graph_run_pk)[0]
    with sqlite3.connect(repo.db_path) as conn:
        conn.row_factory = sqlite3.Row
        evidence = conn.execute(
            "SELECT claim_pk FROM knowledge_relation_evidence WHERE relation_pk=? LIMIT 1",
            (relation.relation_pk,),
        ).fetchone()
        assert evidence is not None
        membership = repo.list_search_corpus_memberships(corpus.search_corpus_run_pk)[0]
        conn.execute(
            """UPDATE verification_results
               SET verdict='PARTIALLY_SUPPORTED'
               WHERE verification_run_pk=? AND target_type='ATOMIC_CLAIM'
                 AND target_pk=? AND dimension='CLAIM_GROUNDING'""",
            (membership.verification_run_pk, evidence["claim_pk"]),
        )
        conn.commit()

    service = GroundedQAService(repository=repo, config=_qa_config(), backend=MultiHopBackend())
    result = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    steps = service.store.load_retrieval_steps(result.qa_run_pk)
    provenance = next(step for step in steps if step.operation_type == "FETCH_RELATION_PROVENANCE")
    assert json.loads(provenance.result_json)["relations"] == []
    relation_items = [item for item in service.store.load_evidence(result.qa_run_pk) if item.item_type == "RELATION"]
    assert relation_items == []


def test_stage1332_reuse_clones_retrieval_audit_without_reexecution(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = MultiHopBackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    kwargs = dict(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="Compare stationarity and its related concept",
        lecture_id=lecture.lecture_id,
    )
    first = service.ask(**kwargs)
    first_steps = service.store.load_retrieval_steps(first.qa_run_pk)
    second = service.ask(**kwargs)
    second_steps = service.store.load_retrieval_steps(second.qa_run_pk)
    assert second.reused is True
    assert second.provider_call_count == 0
    assert backend.plan_calls == 1 and backend.generate_calls == 1 and backend.verify_calls == 1
    assert [(s.operation_type, s.hop_depth, s.graph_run_pk, s.input_json, s.result_json) for s in second_steps] == [
        (s.operation_type, s.hop_depth, s.graph_run_pk, s.input_json, s.result_json) for s in first_steps
    ]
    assert all(a.qa_retrieval_step_pk != b.qa_retrieval_step_pk for a, b in zip(first_steps, second_steps, strict=True))

class MissingExpandBackend(MultiHopBackend):
    def plan(self, *, question, lecture_id, seed_catalog):
        self.plan_calls += 1
        return BackendCall(
            payload={
                "is_multi_part": False,
                "max_graph_hops": 1,
                "subquestions": [
                    {
                        "kind": "RELATION",
                        "text": question,
                        "anchor_ids": [seed_catalog[0].anchor_id],
                        "operations": [
                            "FETCH_SECTION_EVIDENCE",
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


def test_stage1332_relation_plan_missing_expand_graph_is_canonicalized_and_traversed(tmp_path: Path):
    repo, lecture, _, _, graph, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = MissingExpandBackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    result = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="How is stationarity related to the connected concept?",
        lecture_id=lecture.lecture_id,
    )

    plan = service.store.load_plan(result.qa_run_pk)
    assert plan is not None
    subquestions = service.store.load_subquestions(result.qa_run_pk)
    assert len(subquestions) == 1
    assert "EXPAND_GRAPH" in json.loads(subquestions[0].operations_json)

    steps = service.store.load_retrieval_steps(result.qa_run_pk)
    operations = [step.operation_type for step in steps]
    assert "EXPAND_GRAPH" in operations
    expand = next(step for step in steps if step.operation_type == "EXPAND_GRAPH")
    assert expand.graph_run_pk == graph.graph_run_pk
    assert json.loads(expand.result_json)["edges"]

    provenance = next(step for step in steps if step.operation_type == "FETCH_RELATION_PROVENANCE")
    provenance_payload = json.loads(provenance.result_json)
    assert provenance_payload["relations"]
    assert provenance_payload["relations"][0]["relation_evidence_pks"]


def test_stage1332_deterministic_relation_intent_executes_graph_and_provenance(tmp_path: Path):
    repo, lecture, _, _, graph, corpus = _stage131._corpus(tmp_path, with_relation=True)
    backend = FakeQABackend()
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=backend)
    result = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="stationarity 관계를 알려줘",
        lecture_id=lecture.lecture_id,
    )

    plan = service.store.load_plan(result.qa_run_pk)
    assert plan is not None
    assert plan.planner_mode == "DETERMINISTIC"
    assert plan.provider_call_count == 0
    subquestions = service.store.load_subquestions(result.qa_run_pk)
    assert len(subquestions) == 1
    assert subquestions[0].kind == "RELATION"
    operations = json.loads(subquestions[0].operations_json)
    assert operations == [
        "FETCH_SECTION_EVIDENCE",
        "EXPAND_GRAPH",
        "FETCH_RELATION_PROVENANCE",
        "FETCH_ENDPOINT_EVIDENCE",
    ]
    relation_types = json.loads(subquestions[0].relation_types_json)
    assert relation_types == ["CONTRASTS_WITH"]

    steps = service.store.load_retrieval_steps(result.qa_run_pk)
    op_names = [step.operation_type for step in steps]
    assert "EXPAND_GRAPH" in op_names
    provenance = next(step for step in steps if step.operation_type == "FETCH_RELATION_PROVENANCE")
    relations = json.loads(provenance.result_json)["relations"]
    assert relations
    assert all(item["graph_run_pk"] == graph.graph_run_pk for item in relations)
    assert all(item["relation_evidence_pks"] for item in relations)


def test_stage1332_seed_relation_is_not_citation_eligible_without_executor_validation(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    service = GroundedQAService(repository=repo, config=_qa_config(), backend=FakeQABackend())
    result = service.ask(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        question="What is stationarity?",
        lecture_id=lecture.lecture_id,
    )

    subquestions = service.store.load_subquestions(result.qa_run_pk)
    assert len(subquestions) == 1
    assert subquestions[0].kind == "DEFINITION"
    assert "EXPAND_GRAPH" not in json.loads(subquestions[0].operations_json)
    relation_items = [
        item for item in service.store.load_evidence(result.qa_run_pk)
        if item.item_type == "RELATION"
    ]
    assert relation_items == []
