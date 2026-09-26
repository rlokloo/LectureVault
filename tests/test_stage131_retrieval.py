from __future__ import annotations

import importlib.util
from pathlib import Path
import sqlite3

from lecturevault.search.corpus import SearchCorpusBuilder
from lecturevault.search.retrieval import SearchRetriever

_stage131_path = Path(__file__).with_name("test_stage131_search_corpus.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage131_corpus_fixture", _stage131_path)
_fixture = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_fixture)
_graph = _fixture._graph
_complete_pipeline_with_graph = _fixture._complete_pipeline_with_graph


def _logical_fingerprint(db_path: Path):
    with sqlite3.connect(db_path) as conn:
        return tuple(conn.iterdump())


def _corpus(tmp_path: Path, *, with_relation=True):
    repo, lecture, plan, report, backend, graph = _graph(tmp_path, with_relation=with_relation)
    _complete_pipeline_with_graph(repo, lecture, graph.graph_run_pk)
    corpus, _ = SearchCorpusBuilder(repo).build(course_code="TSDA", term="2026F")
    return repo, lecture, plan, report, graph, corpus


def test_stage131_exact_english_korean_and_alias_search(tmp_path: Path):
    repo, lecture, _, _, graph, corpus = _corpus(tmp_path, with_relation=False)
    mention = repo.list_knowledge_concept_mentions(graph_run_pk=graph.graph_run_pk)[0]
    concept = repo.get_knowledge_concept(mention.knowledge_concept_pk)
    assert concept is not None
    repo.add_knowledge_concept_alias(concept.knowledge_concept_pk, "stage thirteen alias", "en")
    retriever = SearchRetriever(repo)

    en = retriever.search(search_corpus_run_pk=corpus.search_corpus_run_pk, query=concept.canonical_name_en)
    assert en.hits and en.hits[0].knowledge_concept_pk == concept.knowledge_concept_pk
    assert en.hits[0].channel == "ACADEMIC_VERIFIED"

    ko = retriever.search(search_corpus_run_pk=corpus.search_corpus_run_pk, query=f"{concept.canonical_name_ko}가 뭐야?")
    assert any(h.knowledge_concept_pk == concept.knowledge_concept_pk for h in ko.hits)

    alias = retriever.search(search_corpus_run_pk=corpus.search_corpus_run_pk, query="stage thirteen alias")
    assert alias.hits[0].knowledge_concept_pk == concept.knowledge_concept_pk
    assert "EXACT_ALIAS" in alias.hits[0].match_types


def test_stage131_claim_summary_relation_and_evidence_are_graph_scoped(tmp_path: Path):
    repo, lecture, _, report, graph, corpus = _corpus(tmp_path, with_relation=True)
    relation = repo.list_knowledge_relations(graph.graph_run_pk)[0]
    source = repo.get_knowledge_concept(relation.source_knowledge_concept_pk)
    assert source is not None
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        query=source.canonical_name_en,
        lecture_id=lecture.lecture_id,
        limit=10,
    )
    root = next(h for h in response.hits if h.knowledge_concept_pk == source.knowledge_concept_pk)
    assert root.claims
    assert root.summaries
    assert all(c.evidence for c in root.claims)
    assert root.relations
    assert all(r.evidence for r in root.relations)
    assert all(h.graph_run_pk == graph.graph_run_pk for h in response.hits)
    assert any("GRAPH_1_HOP" in h.match_types for h in response.hits)


def test_stage131_held_lab_admin_are_separate_and_held_has_no_graph_traversal(tmp_path: Path):
    repo, _, _, report, graph, corpus = _corpus(tmp_path, with_relation=False)
    mention_sections = {m.section_pk for m in repo.list_knowledge_concept_mentions(graph_run_pk=graph.graph_run_pk)}
    sections = repo.list_note_concept_sections(report.resolved_note_run_pk)
    academic_held = next(s for s in sections if s.concept_class == "ACADEMIC" and s.section_pk not in mention_sections)
    lab = next(s for s in sections if s.concept_class == "LAB_PROCEDURE")
    admin = next(s for s in sections if s.concept_class == "ADMINISTRATIVE")
    retriever = SearchRetriever(repo)

    held_hits = retriever.search(search_corpus_run_pk=corpus.search_corpus_run_pk, query=academic_held.display_name_en).hits
    held = next(h for h in held_hits if h.section_pk == academic_held.section_pk)
    assert held.channel == "ACADEMIC_HELD"
    assert held.relations == ()

    lab_hit = retriever.search(search_corpus_run_pk=corpus.search_corpus_run_pk, query=lab.display_name_en).hits[0]
    assert lab_hit.channel == "LAB_PROCEDURE"
    admin_hit = retriever.search(search_corpus_run_pk=corpus.search_corpus_run_pk, query=admin.display_name_en).hits[0]
    assert admin_hit.channel == "ADMINISTRATIVE"


def test_stage131_search_is_read_only_and_lecture_filter_works(tmp_path: Path):
    repo, lecture, _, _, _, corpus = _corpus(tmp_path, with_relation=False)
    before = _logical_fingerprint(repo.db_path)
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        query="time",
        lecture_id=lecture.lecture_id,
    )
    after = _logical_fingerprint(repo.db_path)
    assert response.hits
    assert all(h.lecture_id == lecture.lecture_id for h in response.hits)
    assert after == before
