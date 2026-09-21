from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sqlite3

import pytest

from lecturevault.pipeline.orchestrator import PIPELINE_STEPS
from lecturevault.review_console.service import ReviewConsoleService
from lecturevault.verification.resolution import VerificationResolutionPlanner
from lecturevault.verification.semantic import IndependentSemanticVerificationProcessor

_BASE = Path(__file__).with_name("test_stage101_verification_foundation.py")
_spec = importlib.util.spec_from_file_location("_stage1222_base", _BASE)
_base = importlib.util.module_from_spec(_spec); assert _spec and _spec.loader; _spec.loader.exec_module(_base)
_completed_note_fixture = _base._completed_note_fixture

_RC = Path(__file__).with_name("test_stage1221_review_console.py")
_spec3 = importlib.util.spec_from_file_location("_stage1222_rc", _RC)
_rc = importlib.util.module_from_spec(_spec3); assert _spec3 and _spec3.loader; _spec3.loader.exec_module(_rc)
_app_config = _rc._app_config


_SEM = Path(__file__).with_name("test_stage102_semantic_verification.py")
_spec2 = importlib.util.spec_from_file_location("_stage1222_sem", _SEM)
_sem = importlib.util.module_from_spec(_spec2); assert _spec2 and _spec2.loader; _spec2.loader.exec_module(_sem)
FakeVerifier = _sem.FakeVerifier
_add_primary = _sem._add_primary
_config = _sem._config


def _service(repo, tmp_path: Path):
    cfg = _app_config(tmp_path)
    return ReviewConsoleService(
        app_config=cfg,
        course_configs=(),
        repository=repo,
        vault_path=tmp_path / "vault",
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )


def _stage1222_fixture(tmp_path: Path, *, complete: bool = False):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    backend = FakeVerifier(
        tmp_path / "cache-source",
        resource_verdicts={"ACADEMIC_TREND": "PARTIALLY_SUPPORTED"},
    )
    report = IndependentSemanticVerificationProcessor(
        repository=repo, config=_config(), backend=backend,
        output_root=tmp_path / "verification",
    ).verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    plan = VerificationResolutionPlanner(
        repository=repo, output_root=tmp_path / "resolution"
    ).plan(source_verification_run_pk=report.verification_run_pk)

    run = repo.create_pipeline_run(
        lecture_pk=lecture.lecture_pk,
        contract_version="test-stage1222",
        mode="STANDARD",
        vault_path=tmp_path / "vault",
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    steps = repo.initialize_pipeline_steps(run.pipeline_run_pk, PIPELINE_STEPS)
    by_name = {s.step_name: s for s in steps}
    repo.finish_pipeline_step(
        by_name["NOTE_VERIFICATION"].pipeline_step_run_pk,
        status="REUSED", output_kind="VERIFICATION_RUN",
        output_pk=report.verification_run_pk, reused=True,
    )
    repo.finish_pipeline_step(
        by_name["VERIFICATION_RESOLUTION"].pipeline_step_run_pk,
        status="WAITING_FOR_REVIEW", output_kind="VERIFICATION_RESOLUTION_RUN",
        output_pk=plan.resolution_run_pk,
    )
    if complete:
        with sqlite3.connect(repo.db_path) as con:
            con.execute(
                "UPDATE verification_resolution_runs SET status='COMPLETED', final_status='READY_WITH_HELD_SECTIONS', targeted_verification_run_pk=? WHERE resolution_run_pk=?",
                (report.verification_run_pk, plan.resolution_run_pk),
            )
            con.execute(
                "UPDATE verification_resolutions SET approval_state='APPLIED' WHERE resolution_run_pk=?",
                (plan.resolution_run_pk,),
            )
            con.commit()
    return repo, lecture, report, plan, run


def test_stage1222_read_model_exposes_resource_hold_and_evidence(tmp_path: Path):
    repo, lecture, report, plan, run = _stage1222_fixture(tmp_path)
    snapshot = _service(repo, tmp_path).verification_review(lecture.lecture_id, run.pipeline_run_pk)
    assert snapshot.source_verification_run_pk == report.verification_run_pk
    assert snapshot.resolution_run_pk == plan.resolution_run_pk
    resource = next(item for item in snapshot.items if item.dimension == "RESOURCE_CONSISTENCY")
    assert resource.action == "KEEP_HOLD"
    assert set(resource.allowed_actions) == {"KEEP_HOLD", "ACCEPT_RESOURCE_CONFLICT"}
    assert resource.editable is True
    assert any(ev.source_type == "PRIMARY_RESOURCE_BLOCK" and "verify.pptx" in ev.title for ev in resource.evidence)
    claim_evidence = next(ev for ev in resource.evidence if ev.source_type == "ATOMIC_CLAIM")
    assert claim_evidence.text
    assert claim_evidence.audio_spans
    assert all(span.end_sec >= span.start_sec for span in claim_evidence.audio_spans)


def test_stage1222_apply_and_reject_write_terminal_decision_states(tmp_path: Path):
    repo, lecture, _, plan, run = _stage1222_fixture(tmp_path)
    service = _service(repo, tmp_path)
    snapshot = service.verification_review(lecture.lecture_id, run.pipeline_run_pk)
    resource = next(item for item in snapshot.items if item.dimension == "RESOURCE_CONSISTENCY")
    service.apply_verification_resolution(resolution_pk=resource.resolution_pk, action="KEEP_HOLD")
    assert repo.get_verification_resolution(resource.resolution_pk).approval_state == "APPLIED"

    # Reset only inside this isolated fixture to exercise the explicit Reject action path.
    with sqlite3.connect(repo.db_path) as con:
        con.execute("UPDATE verification_resolutions SET approval_state='AUTO_PROPOSED' WHERE resolution_pk=?", (resource.resolution_pk,))
        con.commit()
    service.reject_verification_resolution(resolution_pk=resource.resolution_pk)
    assert repo.get_verification_resolution(resource.resolution_pk).approval_state == "REJECTED"


def test_stage1222_completed_resolution_is_read_only(tmp_path: Path):
    repo, lecture, _, _, run = _stage1222_fixture(tmp_path, complete=True)
    service = _service(repo, tmp_path)
    snapshot = service.verification_review(lecture.lecture_id, run.pipeline_run_pk)
    assert snapshot.read_only is True
    assert snapshot.final_status == "READY_WITH_HELD_SECTIONS"
    item = next(item for item in snapshot.items if item.dimension == "RESOURCE_CONSISTENCY")
    assert item.editable is False
    with pytest.raises(ValueError, match="read-only"):
        service.apply_verification_resolution(resolution_pk=item.resolution_pk, action="KEEP_HOLD")


def test_stage1222_action_validation_rejects_wrong_dimension_and_incomplete_summary(tmp_path: Path):
    repo, lecture, _, _, run = _stage1222_fixture(tmp_path)
    service = _service(repo, tmp_path)
    snapshot = service.verification_review(lecture.lecture_id, run.pipeline_run_pk)
    resource = next(item for item in snapshot.items if item.dimension == "RESOURCE_CONSISTENCY")
    with pytest.raises(ValueError, match="not allowed"):
        service.apply_verification_resolution(
            resolution_pk=resource.resolution_pk,
            action="REWRITE_SUMMARY_TO_EVIDENCE",
            replacement_text="x", replacement_text_ko="y",
        )


def test_stage1222_repository_exact_evidence_helpers(tmp_path: Path):
    repo, lecture, _, _, run = _stage1222_fixture(tmp_path)
    snapshot = _service(repo, tmp_path).verification_review(lecture.lecture_id, run.pipeline_run_pk)
    resource = next(item for item in snapshot.items if item.dimension == "RESOURCE_CONSISTENCY")
    primary = next(ev for ev in resource.evidence if ev.source_type == "PRIMARY_RESOURCE_BLOCK")
    # Read model is backed by exact PK lookups, not latest-resource guesses.
    raw_ev = next(e for e in repo.list_verification_evidence(snapshot.source_verification_run_pk) if e.evidence_pk == primary.evidence_pk)
    assert repo.get_resource_block(raw_ev.block_pk).block_pk == raw_ev.block_pk
    claim_ev = next(ev for ev in resource.evidence if ev.source_type == "ATOMIC_CLAIM")
    if claim_ev.audio_spans:
        assert repo.get_claim_evidence_span(claim_ev.audio_spans[0].evidence_pk) is not None


def test_stage1222_qt_completed_run_controls_are_read_only(tmp_path: Path, monkeypatch):
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from lecturevault.review_console.window import ReviewConsoleWindow

    repo, lecture, _, _, run = _stage1222_fixture(tmp_path, complete=True)
    app = QApplication.instance() or QApplication([])
    window = ReviewConsoleWindow(service=_service(repo, tmp_path), initial_lecture_id=lecture.lecture_id)
    try:
        window._refresh_verification(lecture.lecture_id, run.pipeline_run_pk)
        resource_row = next(i for i, item in enumerate(window._verification_items) if item.dimension == "RESOURCE_CONSISTENCY")
        window.verification_list.setCurrentRow(resource_row)
        app.processEvents()
        assert window.apply_verification_button.isEnabled() is False
        assert window.reject_verification_button.isEnabled() is False
        assert "READY_WITH_HELD_SECTIONS" in window.verification_final.text()
    finally:
        window.close()
