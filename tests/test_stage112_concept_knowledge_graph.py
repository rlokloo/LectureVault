from __future__ import annotations

from pathlib import Path
import importlib.util
import sqlite3

import pytest

from lecturevault.config import ConceptGraphConfig
from lecturevault.db.schema import SCHEMA_VERSION
from lecturevault.knowledge_graph import (
    ConceptGraphBuilder,
    RelationBackendResult,
    RelationDecision,
    GRAPH_CONTRACT_VERSION,
    GRAPH_EXTRACTOR_VERSION,
    RELATION_TYPES,
)
from lecturevault.publication.concepts import (
    ConceptGraphPublisher,
    ConceptPublicationError,
    CONCEPT_MANAGED_BEGIN,
    CONCEPT_MANAGED_END,
)

_stage11_path = Path(__file__).with_name("test_stage11_obsidian_publication.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage112_fixture", _stage11_path)
_stage11 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage11)
_completed_resolution_fixture = _stage11._completed_resolution_fixture


class FakeRelationBackend:
    def __init__(self, *, with_relation: bool = True):
        self.calls = 0
        self.with_relation = with_relation

    def extract(self, *, lecture_id, concepts, claims):
        self.calls += 1
        relations = ()
        if self.with_relation and len(concepts) >= 2:
            src, dst = concepts[0], concepts[1]
            evidence = next(c for c in claims if c.concept_alias in {src.alias, dst.alias})
            relations = (
                RelationDecision(
                    source_alias=src.alias,
                    relation_type="CONTRASTS_WITH",
                    target_alias=dst.alias,
                    evidence_claim_aliases=(evidence.alias,),
                    rationale="The verified lecture claim directly compares the two supplied concepts.",
                ),
            )
        return RelationBackendResult(
            relations=relations,
            model="fake",
            prompt_version="fake-v1",
            cache_hit=False,
            provider_call_count=1,
            input_tokens=100,
            output_tokens=20,
            estimated_cost_usd=0.001,
        )


def _graph(tmp_path: Path, *, with_relation=True):
    repo, lecture, _, plan, report = _completed_resolution_fixture(tmp_path)
    backend = FakeRelationBackend(with_relation=with_relation)
    cfg = ConceptGraphConfig(model="fake")
    graph = ConceptGraphBuilder(
        repository=repo,
        config=cfg,
        backend=backend,
        output_root=tmp_path / "concept_graph",
        cache_root=tmp_path / "cache",
    ).build(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    return repo, lecture, plan, report, backend, graph


def test_stage112_schema_v16_and_tables(tmp_path: Path):
    repo, *_ = _completed_resolution_fixture(tmp_path)
    assert SCHEMA_VERSION == 22
    conn = sqlite3.connect(repo.db_path)
    try:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "22"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {
            "concept_graph_runs", "knowledge_concepts", "knowledge_concept_aliases",
            "knowledge_concept_mentions", "knowledge_relations", "knowledge_relation_evidence",
            "concept_note_publications", "concept_graph_projection_selections",
            "lecture_anchor_publications",
        } <= tables
    finally:
        conn.close()


def test_stage112_only_ready_academic_sections_become_nodes_and_build_reuses(tmp_path: Path):
    repo, lecture, plan, report, backend, graph = _graph(tmp_path, with_relation=False)
    mentions = repo.list_knowledge_concept_mentions(graph_run_pk=graph.graph_run_pk)
    resolved_sections = {s.section_pk: s for s in repo.list_note_concept_sections(report.resolved_note_run_pk)}
    assert mentions
    assert all(resolved_sections[m.section_pk].concept_class == "ACADEMIC" for m in mentions)
    # A held academic trend section and every lab/admin section are excluded.
    assert all(resolved_sections[m.section_pk].concept_id != "ACADEMIC_TREND" for m in mentions)
    assert graph.provider_call_count == 1

    again = ConceptGraphBuilder(
        repository=repo,
        config=ConceptGraphConfig(model="fake"),
        backend=backend,
        output_root=tmp_path / "concept_graph",
        cache_root=tmp_path / "cache",
    ).build(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    assert again.graph_run_pk == graph.graph_run_pk
    assert again.reused is True
    assert again.provider_call_count == 0
    assert backend.calls == 1


def test_stage112_relations_have_supported_claim_evidence_and_no_related_to(tmp_path: Path):
    repo, _, _, _, _, graph = _graph(tmp_path, with_relation=True)
    relations = repo.list_knowledge_relations(graph.graph_run_pk)
    assert len(relations) == 1
    assert relations[0].relation_type in RELATION_TYPES
    assert relations[0].relation_type != "RELATED_TO"
    evidence = repo.list_knowledge_relation_evidence(relations[0].relation_pk)
    assert evidence
    verification = repo.get_concept_graph_run(graph.graph_run_pk)
    results = repo.list_verification_results(verification.verification_run_pk)
    supported = {r.target_pk for r in results if r.dimension == "CLAIM_GROUNDING" and r.verdict == "SUPPORTED"}
    assert all(e.claim_pk in supported for e in evidence)


def test_stage112_publish_creates_concept_notes_and_linked_lecture_note(tmp_path: Path):
    repo, lecture, _, _, _, graph = _graph(tmp_path, with_relation=True)
    vault = tmp_path / "vault"
    pub = ConceptGraphPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk
    )
    assert pub.concept_note_count > 0
    assert pub.concept_note_created_count == pub.concept_note_count
    lecture_text = pub.lecture_output_path.read_text(encoding="utf-8")
    assert "[[LectureVault/Concepts/" in lecture_text
    assert "lecturevault/lecture" in lecture_text
    concept_files = sorted((vault / "LectureVault" / "Concepts").glob("*.md"))
    assert len(concept_files) == pub.concept_note_count
    text = concept_files[0].read_text(encoding="utf-8")
    assert CONCEPT_MANAGED_BEGIN in text and CONCEPT_MANAGED_END in text
    assert "## Personal Notes" in text
    assert "## Appears In" in text
    assert "[[LectureVault/Lectures/" in text


def test_stage112_personal_notes_survive_and_managed_block_edit_is_refused(tmp_path: Path):
    repo, lecture, _, _, _, graph = _graph(tmp_path, with_relation=False)
    vault = tmp_path / "vault"
    publisher = ConceptGraphPublisher(repository=repo, vault_path=vault)
    publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk)
    concept_file = sorted((vault / "LectureVault" / "Concepts").glob("*.md"))[0]
    original = concept_file.read_text(encoding="utf-8")
    concept_file.write_text(original + "\nMy personal note survives.\n", encoding="utf-8")
    publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk)
    assert "My personal note survives." in concept_file.read_text(encoding="utf-8")

    tampered = concept_file.read_text(encoding="utf-8").replace("## Lecture-grounded Knowledge", "## Lecture-grounded Knowledge EDITED", 1)
    concept_file.write_text(tampered, encoding="utf-8")
    with pytest.raises(ConceptPublicationError):
        publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk)


def test_stage112_versions_frozen():
    assert GRAPH_CONTRACT_VERSION == "stage1121-concept-knowledge-graph-v2"
    assert GRAPH_EXTRACTOR_VERSION == "stage1121-grounded-relations-v2"
