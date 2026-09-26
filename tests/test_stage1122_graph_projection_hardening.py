from __future__ import annotations

from datetime import timedelta
from pathlib import Path
import importlib.util
import sqlite3

import pytest

from lecturevault.publication.concepts import ConceptGraphPublisher, ConceptPublicationError
from lecturevault.publication.obsidian import ObsidianPublisher
from lecturevault.db.schema import initialize_database, SCHEMA_VERSION

_stage112_path = Path(__file__).with_name("test_stage112_concept_knowledge_graph.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage1122_fixture", _stage112_path)
_stage112 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage112)
_graph = _stage112._graph


def _clone_graph(repo, source_graph_pk: str, *, lecture_pk: str | None = None, relation_type: str | None = None):
    source = repo.get_concept_graph_run(source_graph_pk)
    assert source is not None
    target_lecture_pk = lecture_pk or source.lecture_pk
    # Make an immutable, distinct completed run with the same eligible mentions.
    seed = (source_graph_pk + target_lecture_pk + str(relation_type)).encode("utf-8")
    import hashlib
    identity = hashlib.sha256(seed).hexdigest()
    run, reused = repo.create_concept_graph_run(
        lecture_pk=target_lecture_pk,
        resolution_run_pk=source.resolution_run_pk,
        resolved_note_run_pk=source.resolved_note_run_pk,
        verification_run_pk=source.verification_run_pk,
        contract_version=source.contract_version,
        extractor_version=source.extractor_version,
        input_hash=identity,
        provider=source.provider,
        model=source.model,
        reasoning_effort=source.reasoning_effort,
        prompt_version=source.prompt_version,
        prompt_sha256=source.prompt_sha256,
        output_schema_sha256=source.output_schema_sha256,
    )
    assert reused is False
    source_mentions = repo.list_knowledge_concept_mentions(graph_run_pk=source_graph_pk)
    for mention in source_mentions:
        repo.add_knowledge_concept_mention(
            graph_run_pk=run.graph_run_pk,
            knowledge_concept_pk=mention.knowledge_concept_pk,
            lecture_pk=target_lecture_pk,
            concept_pk=mention.concept_pk,
            section_pk=mention.section_pk,
            concept_id=mention.concept_id,
            publication_state=mention.publication_state,
        )
    if relation_type is not None and len(source_mentions) >= 2:
        repo.add_knowledge_relation(
            graph_run_pk=run.graph_run_pk,
            source_knowledge_concept_pk=source_mentions[0].knowledge_concept_pk,
            relation_type=relation_type,
            target_knowledge_concept_pk=source_mentions[1].knowledge_concept_pk,
            rationale="Synthetic projection regression relation.",
        )
    artifact = Path(repo.db_path).parent / f"{run.graph_run_pk}.json"
    report = Path(repo.db_path).parent / f"{run.graph_run_pk}.md"
    artifact.write_text("{}", encoding="utf-8")
    report.write_text("ok", encoding="utf-8")
    return repo.finalize_concept_graph_run(
        run.graph_run_pk,
        artifact_path=artifact,
        artifact_sha256="0" * 64,
        report_path=report,
        report_sha256="1" * 64,
    )


def _concept_path(repo, vault: Path, concept_pk: str) -> Path:
    concept = repo.get_knowledge_concept(concept_pk)
    assert concept is not None
    return vault / "LectureVault" / "Concepts" / f"{concept.note_slug}.md"


def test_stage1122_reuses_existing_stage112_linked_lecture_publication(tmp_path: Path):
    repo, lecture, plan, _, _, graph = _graph(tmp_path, with_relation=False)
    vault = tmp_path / "vault"

    link_map = {}
    for mention in repo.list_knowledge_concept_mentions(graph_run_pk=graph.graph_run_pk):
        concept = repo.get_knowledge_concept(mention.knowledge_concept_pk)
        assert concept is not None
        link_map[mention.concept_id] = f"LectureVault/Concepts/{concept.note_slug}"

    legacy = ObsidianPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id,
        resolution_run_pk=plan.resolution_run_pk,
        concept_links=link_map,
        renderer_version="stage112-concept-linked-obsidian-v1",
        contract_version="stage112-concept-linked-publication-v1",
        graph_run_pk=graph.graph_run_pk,
    )
    assert legacy.version_number == 1
    assert legacy.reused is False

    projected = ConceptGraphPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk
    )

    assert projected.lecture_reused is True
    assert projected.lecture_version_number == legacy.version_number
    assert projected.lecture_output_path == legacy.output_path
    assert len(repo.list_published_notes_for_target(
        vault_path=vault, lecture_notes_dir="LectureVault"
    )) == 1


def test_stage1122_old_graph_relation_does_not_leak_into_new_projection(tmp_path: Path):
    repo, lecture, _, _, _, old_graph = _graph(tmp_path, with_relation=True)
    vault = tmp_path / "vault"
    publisher = ConceptGraphPublisher(repository=repo, vault_path=vault)
    publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=old_graph.graph_run_pk)
    old_relation = repo.list_knowledge_relations(old_graph.graph_run_pk)[0]
    source_path = _concept_path(repo, vault, old_relation.source_knowledge_concept_pk)
    target_path = _concept_path(repo, vault, old_relation.target_knowledge_concept_pk)
    assert "Contrasts with" in source_path.read_text(encoding="utf-8")
    assert "Contrasts with" in target_path.read_text(encoding="utf-8")

    new_graph = _clone_graph(repo, old_graph.graph_run_pk, relation_type=None)
    publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=new_graph.graph_run_pk)

    assert repo.list_knowledge_relations(old_graph.graph_run_pk)  # history remains intact
    assert repo.list_knowledge_relations(new_graph.graph_run_pk) == []
    assert "Contrasts with" not in source_path.read_text(encoding="utf-8")
    assert "Contrasts with" not in target_path.read_text(encoding="utf-8")
    selected = repo.get_concept_graph_projection_selection(
        lecture_pk=lecture.lecture_pk,
        vault_path=vault,
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    assert selected is not None and selected.graph_run_pk == new_graph.graph_run_pk


def test_stage1122_used_for_reverse_label_is_uses_without_flipping_db_edge(tmp_path: Path):
    repo, lecture, _, _, _, base_graph = _graph(tmp_path, with_relation=False)
    used_graph = _clone_graph(repo, base_graph.graph_run_pk, relation_type="USED_FOR")
    relation = repo.list_knowledge_relations(used_graph.graph_run_pk)[0]
    vault = tmp_path / "vault"
    ConceptGraphPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, graph_run_pk=used_graph.graph_run_pk
    )
    source_text = _concept_path(repo, vault, relation.source_knowledge_concept_pk).read_text(encoding="utf-8")
    target_text = _concept_path(repo, vault, relation.target_knowledge_concept_pk).read_text(encoding="utf-8")
    assert "**Used for:**" in source_text
    assert "**Uses:**" in target_text
    assert "Used by" not in target_text
    persisted = repo.list_knowledge_relations(used_graph.graph_run_pk)[0]
    assert persisted.source_knowledge_concept_pk == relation.source_knowledge_concept_pk
    assert persisted.target_knowledge_concept_pk == relation.target_knowledge_concept_pk


def test_stage1122_anchor_is_stable_idempotent_and_protects_user_content(tmp_path: Path):
    repo, lecture, _, _, _, graph = _graph(tmp_path, with_relation=False)
    vault = tmp_path / "vault"
    publisher = ConceptGraphPublisher(repository=repo, vault_path=vault)
    first = publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk)
    anchor = first.anchor_output_path
    assert anchor == vault / "LectureVault" / "Lectures" / f"{lecture.lecture_id}.md"
    text = anchor.read_text(encoding="utf-8")
    assert "## Latest Verified Publication" in text
    assert f"[[LectureVault/TSDA/" in text
    assert "## Active Academic Concepts" in text

    anchor.write_text(text + "\nUSER ANCHOR NOTE\n", encoding="utf-8")
    before = anchor.stat().st_mtime_ns
    second = publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk)
    assert second.lecture_reused is True
    assert second.anchor_created is False and second.anchor_updated is False
    assert anchor.stat().st_mtime_ns == before
    assert "USER ANCHOR NOTE" in anchor.read_text(encoding="utf-8")

    tampered = anchor.read_text(encoding="utf-8").replace(
        "## Latest Verified Publication", "## Latest Verified Publication EDITED", 1
    )
    anchor.write_text(tampered, encoding="utf-8")
    with pytest.raises(ConceptPublicationError):
        publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk)


def test_stage1122_replacing_one_lecture_selection_preserves_other_lecture_relation(tmp_path: Path):
    repo, lecture1, _, _, _, old_l1 = _graph(tmp_path, with_relation=True)
    course = repo.get_course_by_pk(lecture1.course_pk)
    assert course is not None
    lecture2, _ = repo.create_lecture(
        course_code=course.course_code,
        term=course.term,
        lecture_sequence=lecture1.lecture_sequence + 1,
        lecture_date=lecture1.lecture_date + timedelta(days=1),
        create_pipeline_job=False,
    )
    l2_graph = _clone_graph(repo, old_l1.graph_run_pk, lecture_pk=lecture2.lecture_pk, relation_type="PART_OF")
    vault = tmp_path / "vault"
    repo.set_concept_graph_projection_selection(
        lecture_pk=lecture2.lecture_pk,
        graph_run_pk=l2_graph.graph_run_pk,
        vault_path=vault,
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    publisher = ConceptGraphPublisher(repository=repo, vault_path=vault)
    publisher.publish(lecture_id=lecture1.lecture_id, graph_run_pk=old_l1.graph_run_pk)

    l2_relation = repo.list_knowledge_relations(l2_graph.graph_run_pk)[0]
    l2_source = _concept_path(repo, vault, l2_relation.source_knowledge_concept_pk)
    assert "**Part of:**" in l2_source.read_text(encoding="utf-8")

    new_l1 = _clone_graph(repo, old_l1.graph_run_pk, relation_type=None)
    publisher.publish(lecture_id=lecture1.lecture_id, graph_run_pk=new_l1.graph_run_pk)
    text = l2_source.read_text(encoding="utf-8")
    assert "**Part of:**" in text  # L2 remains active
    # The old L1 relation no longer participates after replacing only L1's selection.
    assert "Contrasts with" not in text
    l2_selected = repo.get_concept_graph_projection_selection(
        lecture_pk=lecture2.lecture_pk,
        vault_path=vault,
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    assert l2_selected is not None and l2_selected.graph_run_pk == l2_graph.graph_run_pk


def test_stage1122_v16_to_v17_additive_migration_preserves_graph_history(tmp_path: Path):
    repo, _, _, _, _, graph = _graph(tmp_path, with_relation=True)
    old_relation_pks = [r.relation_pk for r in repo.list_knowledge_relations(graph.graph_run_pk)]
    conn = sqlite3.connect(repo.db_path)
    try:
        conn.execute("DROP TABLE lecture_anchor_publications")
        conn.execute("DROP TABLE concept_graph_projection_selections")
        conn.execute("UPDATE schema_meta SET value='16' WHERE key='schema_version'")
        conn.commit()
    finally:
        conn.close()

    initialize_database(repo.db_path)
    assert SCHEMA_VERSION == 19
    conn = sqlite3.connect(repo.db_path)
    try:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "19"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"concept_graph_projection_selections", "lecture_anchor_publications"} <= tables
        preserved = [r[0] for r in conn.execute(
            "SELECT relation_pk FROM knowledge_relations WHERE graph_run_pk=? ORDER BY relation_pk",
            (graph.graph_run_pk,),
        )]
        assert preserved == sorted(old_relation_pks)
    finally:
        conn.close()


def _rewrite_file_as_crlf(path: Path, *, suffix: str = "") -> None:
    text = path.read_bytes().decode("utf-8")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    path.write_bytes((normalized.replace("\n", "\r\n") + suffix).encode("utf-8"))


def test_stage1122_crlf_user_edits_do_not_trigger_false_managed_conflicts(tmp_path: Path):
    repo, lecture, _, _, _, graph = _graph(tmp_path, with_relation=False)
    vault = tmp_path / "vault"
    publisher = ConceptGraphPublisher(repository=repo, vault_path=vault)
    first = publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk)

    concept_file = sorted((vault / "LectureVault" / "Concepts").glob("*.md"))[0]
    anchor_file = first.anchor_output_path
    _rewrite_file_as_crlf(concept_file, suffix="\r\nUSER CONCEPT NOTE\r\n")
    _rewrite_file_as_crlf(anchor_file, suffix="\r\nUSER ANCHOR NOTE\r\n")
    concept_before = concept_file.stat().st_mtime_ns
    anchor_before = anchor_file.stat().st_mtime_ns

    second = publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk)

    assert second.lecture_reused is True
    assert second.concept_note_updated_count == 0
    assert second.anchor_updated is False
    assert concept_file.stat().st_mtime_ns == concept_before
    assert anchor_file.stat().st_mtime_ns == anchor_before
    assert b"USER CONCEPT NOTE" in concept_file.read_bytes()
    assert b"USER ANCHOR NOTE" in anchor_file.read_bytes()

    # Newline canonicalization must not weaken managed-content protection.
    tampered = concept_file.read_bytes().decode("utf-8").replace(
        "## Lecture-grounded Knowledge", "## Lecture-grounded Knowledge EDITED", 1
    )
    concept_file.write_bytes(tampered.encode("utf-8"))
    with pytest.raises(ConceptPublicationError):
        publisher.publish(lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk)
