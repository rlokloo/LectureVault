from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import sqlite3

import pytest

from lecturevault.pipeline.orchestrator import PIPELINE_STEPS
from lecturevault.publication.concepts import ConceptGraphPublisher
from lecturevault.publication.obsidian import ObsidianPublisher
from lecturevault.review_console.service import ReviewConsoleService

_STAGE112 = Path(__file__).with_name("test_stage112_concept_knowledge_graph.py")
_spec = importlib.util.spec_from_file_location("_stage1223_graph", _STAGE112)
_graph_mod = importlib.util.module_from_spec(_spec); assert _spec and _spec.loader; _spec.loader.exec_module(_graph_mod)
_graph = _graph_mod._graph

_STAGE11 = Path(__file__).with_name("test_stage11_obsidian_publication.py")
_spec2 = importlib.util.spec_from_file_location("_stage1223_pub", _STAGE11)
_pub_mod = importlib.util.module_from_spec(_spec2); assert _spec2 and _spec2.loader; _spec2.loader.exec_module(_pub_mod)
_completed_resolution_fixture = _pub_mod._completed_resolution_fixture

_RC = Path(__file__).with_name("test_stage1221_review_console.py")
_spec3 = importlib.util.spec_from_file_location("_stage1223_rc", _RC)
_rc = importlib.util.module_from_spec(_spec3); assert _spec3 and _spec3.loader; _spec3.loader.exec_module(_rc)
_app_config = _rc._app_config


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _logical_db_sha(path: Path) -> str:
    """Hash logical SQLite content, not WAL/checkpoint-dependent file bytes."""
    with sqlite3.connect(path) as con:
        dump = "\n".join(con.iterdump())
    return hashlib.sha256(dump.encode("utf-8")).hexdigest()


def _service(repo, tmp_path: Path, vault: Path) -> ReviewConsoleService:
    return ReviewConsoleService(
        app_config=_app_config(tmp_path), course_configs=(), repository=repo,
        vault_path=vault, lecture_notes_dir="LectureVault", concepts_dir="LectureVault/Concepts",
    )


def _pipeline(repo, lecture, *, vault: Path, resolution_run_pk: str, graph_run_pk: str | None = None):
    run = repo.create_pipeline_run(
        lecture_pk=lecture.lecture_pk, contract_version="test-stage1223", mode="STANDARD",
        vault_path=vault, lecture_notes_dir="LectureVault", concepts_dir="LectureVault/Concepts",
    )
    steps = {s.step_name: s for s in repo.initialize_pipeline_steps(run.pipeline_run_pk, PIPELINE_STEPS)}
    repo.finish_pipeline_step(
        steps["VERIFICATION_RESOLUTION"].pipeline_step_run_pk,
        status="REUSED", output_kind="VERIFICATION_RESOLUTION_RUN", output_pk=resolution_run_pk, reused=True,
    )
    if graph_run_pk:
        repo.finish_pipeline_step(
            steps["CONCEPT_GRAPH_BUILD"].pipeline_step_run_pk,
            status="REUSED", output_kind="CONCEPT_GRAPH_RUN", output_pk=graph_run_pk, reused=True,
        )
    return run


def _table_counts(db: Path):
    with sqlite3.connect(db) as con:
        return {
            name: con.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in ("note_publication_runs", "published_notes", "artifacts")
        }


def test_stage1223_prepare_unpublished_does_not_create_rows_or_files(tmp_path: Path):
    repo, lecture, _, plan, _ = _completed_resolution_fixture(tmp_path)
    vault = tmp_path / "vault"
    publisher = ObsidianPublisher(repository=repo, vault_path=vault)
    before = _table_counts(repo.db_path)
    before_db = _logical_db_sha(repo.db_path)

    preview = publisher.prepare(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)

    assert preview.would_reuse is False
    assert preview.publication_run_pk is None
    assert preview.published_note_pk is None
    assert not preview.output_path.exists()
    assert _table_counts(repo.db_path) == before
    assert _logical_db_sha(repo.db_path) == before_db
    assert not vault.exists()


def test_stage1223_prepare_plain_is_side_effect_free_and_reuses(tmp_path: Path):
    repo, lecture, _, plan, _ = _completed_resolution_fixture(tmp_path)
    vault = tmp_path / "vault"
    publisher = ObsidianPublisher(repository=repo, vault_path=vault)
    published = publisher.publish(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    before_counts = _table_counts(repo.db_path)
    before_db = _logical_db_sha(repo.db_path)
    before_file = _sha(published.output_path)

    preview = publisher.prepare(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)

    assert preview.would_reuse is True
    assert preview.published_note_pk == published.published_note_pk
    assert preview.version_number == published.version_number
    assert preview.markdown == published.output_path.read_text(encoding="utf-8")
    assert _table_counts(repo.db_path) == before_counts
    assert _logical_db_sha(repo.db_path) == before_db
    assert _sha(published.output_path) == before_file


def test_stage1223_graph_preview_distinguishes_active_from_historical_latest(tmp_path: Path):
    repo, lecture, plan, _, _, graph = _graph(tmp_path, with_relation=True)
    vault = tmp_path / "vault"
    graph_pub = ConceptGraphPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk
    )
    plain = ObsidianPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk
    )
    assert plain.version_number > graph_pub.lecture_version_number
    run = _pipeline(
        repo, lecture, vault=vault, resolution_run_pk=plan.resolution_run_pk, graph_run_pk=graph.graph_run_pk
    )
    before_counts = _table_counts(repo.db_path)
    before_markdown = {p: _sha(p) for p in vault.rglob("*.md")}

    snapshot = _service(repo, tmp_path, vault).publication_preview(lecture.lecture_id, run.pipeline_run_pk)

    assert snapshot.publishable is True
    assert snapshot.preview_mode == "ACTIVE_GRAPH_LINKED"
    assert snapshot.graph_run_pk == graph.graph_run_pk
    assert snapshot.would_reuse is True
    assert snapshot.active_version == graph_pub.lecture_version_number
    assert snapshot.active_published_note_pk != plain.published_note_pk
    assert snapshot.historical_highest_version == plain.version_number
    assert snapshot.candidate_version == graph_pub.lecture_version_number
    assert snapshot.active_concept_count > 0
    assert snapshot.active_relation_count == 1
    assert "[[LectureVault/Concepts/" in snapshot.markdown
    assert "Held for Review" in snapshot.markdown
    assert _table_counts(repo.db_path) == before_counts
    assert {p: _sha(p) for p in vault.rglob("*.md")} == before_markdown


def test_stage1223_user_edited_active_note_proposes_next_immutable_version(tmp_path: Path):
    repo, lecture, plan, _, _, graph = _graph(tmp_path, with_relation=False)
    vault = tmp_path / "vault"
    graph_pub = ConceptGraphPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk
    )
    plain = ObsidianPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk
    )
    graph_pub.lecture_output_path.write_text(
        graph_pub.lecture_output_path.read_text(encoding="utf-8") + "\nUSER EDIT\n", encoding="utf-8"
    )
    run = _pipeline(repo, lecture, vault=vault, resolution_run_pk=plan.resolution_run_pk, graph_run_pk=graph.graph_run_pk)

    snapshot = _service(repo, tmp_path, vault).publication_preview(lecture.lecture_id, run.pipeline_run_pk)

    assert snapshot.would_reuse is False
    assert snapshot.active_version == graph_pub.lecture_version_number
    assert snapshot.historical_highest_version == plain.version_number
    assert snapshot.candidate_version == plain.version_number + 1
    assert snapshot.candidate_path and snapshot.candidate_path.endswith(f"__v{snapshot.candidate_version:03d}.md")


def test_stage1223_projection_conflict_detection_is_read_only(tmp_path: Path):
    repo, lecture, plan, _, _, graph = _graph(tmp_path, with_relation=False)
    vault = tmp_path / "vault"
    ConceptGraphPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk
    )
    run = _pipeline(repo, lecture, vault=vault, resolution_run_pk=plan.resolution_run_pk, graph_run_pk=graph.graph_run_pk)
    concept_file = sorted((vault / "LectureVault" / "Concepts").glob("*.md"))[0]
    concept_file.write_text(
        concept_file.read_text(encoding="utf-8").replace(
            "## Lecture-grounded Knowledge", "## Lecture-grounded Knowledge EDITED", 1
        ), encoding="utf-8"
    )
    records = repo.list_concept_note_publications(vault_path=vault, concepts_dir="LectureVault/Concepts")
    target = next(r for r in records if Path(r.output_path) == concept_file.resolve())
    assert target.status == "ACTIVE"
    before_db = _logical_db_sha(repo.db_path)

    snapshot = _service(repo, tmp_path, vault).publication_preview(lecture.lecture_id, run.pipeline_run_pk)

    assert snapshot.projection_conflicts
    assert any("Managed concept block differs" in x for x in snapshot.projection_conflicts)
    assert repo.get_concept_note_publication(
        knowledge_concept_pk=target.knowledge_concept_pk, vault_path=vault, concepts_dir="LectureVault/Concepts"
    ).status == "ACTIVE"
    assert _logical_db_sha(repo.db_path) == before_db


def test_stage1223_anchor_conflict_detection_is_read_only(tmp_path: Path):
    repo, lecture, plan, _, _, graph = _graph(tmp_path, with_relation=False)
    vault = tmp_path / "vault"
    pub = ConceptGraphPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk
    )
    run = _pipeline(repo, lecture, vault=vault, resolution_run_pk=plan.resolution_run_pk, graph_run_pk=graph.graph_run_pk)
    anchor = pub.anchor_output_path
    anchor.write_text(
        anchor.read_text(encoding="utf-8").replace(
            "## Latest Verified Publication", "## Latest Verified Publication EDITED", 1
        ), encoding="utf-8"
    )
    record = repo.get_lecture_anchor_publication(
        lecture_pk=lecture.lecture_pk, vault_path=vault, lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    assert record is not None and record.status == "ACTIVE"

    snapshot = _service(repo, tmp_path, vault).publication_preview(lecture.lecture_id, run.pipeline_run_pk)

    assert any("Managed lecture anchor differs" in x for x in snapshot.projection_conflicts)
    after = repo.get_lecture_anchor_publication(
        lecture_pk=lecture.lecture_pk, vault_path=vault, lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    assert after is not None and after.status == "ACTIVE"
    # SQLite WAL/checkpoint bookkeeping may change database bytes on a read-only
    # connection in isolated tests; the persisted registry state must remain unchanged.
    assert after == record


def test_stage1223_fully_held_resolution_is_not_publishable(tmp_path: Path):
    repo, lecture, _, plan, _ = _completed_resolution_fixture(tmp_path)
    vault = tmp_path / "vault"
    with sqlite3.connect(repo.db_path) as con:
        con.execute(
            "UPDATE verification_resolution_runs SET final_status='HOLD' WHERE resolution_run_pk=?",
            (plan.resolution_run_pk,),
        )
        con.commit()
    run = _pipeline(repo, lecture, vault=vault, resolution_run_pk=plan.resolution_run_pk)
    snapshot = _service(repo, tmp_path, vault).publication_preview(lecture.lecture_id, run.pipeline_run_pk)
    assert snapshot.publishable is False
    assert "fully held" in (snapshot.error_message or "").lower()
    assert snapshot.markdown == ""


def test_stage1223_qt_preview_renders_read_only_metadata(tmp_path: Path):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from lecturevault.review_console.window import ReviewConsoleWindow

    repo, lecture, plan, _, _, graph = _graph(tmp_path, with_relation=True)
    vault = tmp_path / "vault"
    ConceptGraphPublisher(repository=repo, vault_path=vault).publish(
        lecture_id=lecture.lecture_id, graph_run_pk=graph.graph_run_pk
    )
    run = _pipeline(repo, lecture, vault=vault, resolution_run_pk=plan.resolution_run_pk, graph_run_pk=graph.graph_run_pk)
    app = QApplication.instance() or QApplication([])
    window = ReviewConsoleWindow(service=_service(repo, tmp_path, vault), initial_lecture_id=lecture.lecture_id)
    try:
        window._refresh_preview(lecture.lecture_id, run.pipeline_run_pk)
        app.processEvents()
        assert "ACTIVE_GRAPH_LINKED" in window.preview_status.text()
        assert "Would reuse: YES" in window.preview_status.text()
        assert "active concepts=" in window.preview_graph.text()
        assert window.preview_markdown.isReadOnly()
        assert "Lecture Evidence" in window.preview_markdown.toPlainText()
    finally:
        window.close()
