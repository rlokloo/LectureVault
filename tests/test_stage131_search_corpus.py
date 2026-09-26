from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path
import sqlite3

from lecturevault.db.schema import SCHEMA_VERSION
from lecturevault.search.corpus import SearchCorpusBuilder
from lecturevault.search.retrieval import SearchRetriever

_stage112_path = Path(__file__).with_name("test_stage112_concept_knowledge_graph.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage131_fixture", _stage112_path)
_stage112 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage112)
_graph = _stage112._graph


def _complete_pipeline_with_graph(repo, lecture, graph_run_pk: str):
    run = repo.create_pipeline_run(
        lecture_pk=lecture.lecture_pk,
        contract_version="stage121-artifact-aware-pipeline-v1",
        mode="STANDARD",
        vault_path=Path(repo.db_path).parent / "vault",
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    steps = repo.initialize_pipeline_steps(run.pipeline_run_pk, ["CONCEPT_GRAPH_BUILD"])
    step = repo.start_pipeline_step(steps[0].pipeline_step_run_pk)
    repo.finish_pipeline_step(
        step.pipeline_step_run_pk,
        status="COMPLETED",
        output_kind="CONCEPT_GRAPH_RUN",
        output_pk=graph_run_pk,
        reused=False,
    )
    return repo.update_pipeline_run_status(run.pipeline_run_pk, status="COMPLETED", completed=True)


def _clone_without_relations(repo, graph, tmp_path: Path):
    source = repo.get_concept_graph_run(graph.graph_run_pk)
    assert source is not None
    input_hash = hashlib.sha256((source.input_hash + "fresh-no-rel").encode()).hexdigest()
    run, reused = repo.create_concept_graph_run(
        lecture_pk=source.lecture_pk,
        resolution_run_pk=source.resolution_run_pk,
        resolved_note_run_pk=source.resolved_note_run_pk,
        verification_run_pk=source.verification_run_pk,
        contract_version=source.contract_version,
        extractor_version=source.extractor_version,
        input_hash=input_hash,
        provider=source.provider,
        model=source.model,
        reasoning_effort=source.reasoning_effort,
        prompt_version=source.prompt_version,
        prompt_sha256=source.prompt_sha256,
        output_schema_sha256=source.output_schema_sha256,
    )
    assert reused is False
    for mention in repo.list_knowledge_concept_mentions(graph_run_pk=source.graph_run_pk):
        repo.add_knowledge_concept_mention(
            graph_run_pk=run.graph_run_pk,
            knowledge_concept_pk=mention.knowledge_concept_pk,
            lecture_pk=mention.lecture_pk,
            concept_pk=mention.concept_pk,
            section_pk=mention.section_pk,
            concept_id=mention.concept_id,
            publication_state=mention.publication_state,
        )
    artifact = tmp_path / f"{run.graph_run_pk}.json"
    report = tmp_path / f"{run.graph_run_pk}.md"
    artifact.write_text("{}\n", encoding="utf-8")
    report.write_text("search corpus regression\n", encoding="utf-8")
    return repo.finalize_concept_graph_run(
        run.graph_run_pk,
        artifact_path=artifact,
        artifact_sha256=hashlib.sha256(artifact.read_bytes()).hexdigest(),
        report_path=report,
        report_sha256=hashlib.sha256(report.read_bytes()).hexdigest(),
    )


def test_stage131_schema_v19_adds_search_corpus_tables(tmp_path: Path):
    repo, *_ = _graph(tmp_path, with_relation=False)
    assert SCHEMA_VERSION == 21
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "21"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"search_corpus_runs", "search_corpus_memberships"} <= tables


def test_stage131_corpus_selects_latest_completed_pipeline_graph_and_reuses_identity(tmp_path: Path):
    repo, lecture, _, _, _, old_graph = _graph(tmp_path, with_relation=True)
    _complete_pipeline_with_graph(repo, lecture, old_graph.graph_run_pk)
    new_graph = _clone_without_relations(repo, old_graph, tmp_path)
    _complete_pipeline_with_graph(repo, lecture, new_graph.graph_run_pk)

    builder = SearchCorpusBuilder(repo)
    first, reused = builder.build(course_code="TSDA", term="2026F")
    assert reused is False
    members = repo.list_search_corpus_memberships(first.search_corpus_run_pk)
    assert len(members) == 1
    assert members[0].graph_run_pk == new_graph.graph_run_pk

    # The old graph had a relation; the selected newer graph does not. It must not leak into search.
    old_relation = repo.list_knowledge_relations(old_graph.graph_run_pk)[0]
    old_source = repo.get_knowledge_concept(old_relation.source_knowledge_concept_pk)
    assert old_source is not None
    response = SearchRetriever(repo).search(
        search_corpus_run_pk=first.search_corpus_run_pk, query=old_source.canonical_name_en
    )
    selected_hit = next(h for h in response.hits if h.knowledge_concept_pk == old_source.knowledge_concept_pk)
    assert selected_hit.relations == ()

    # A later audit-only pipeline run selecting the same graph must not change corpus identity.
    _complete_pipeline_with_graph(repo, lecture, new_graph.graph_run_pk)
    second, reused2 = builder.build(course_code="TSDA", term="2026F")
    assert reused2 is True
    assert second.search_corpus_run_pk == first.search_corpus_run_pk
    assert len(repo.list_search_corpus_runs(course_pk=lecture.course_pk)) == 1
