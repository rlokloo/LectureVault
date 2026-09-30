from __future__ import annotations

from pathlib import Path
import importlib.util
import sqlite3

from lecturevault.config import VerificationConfig
from lecturevault.db.schema import SCHEMA_VERSION
from lecturevault.verification.resolution import (
    RESOLUTION_CONTRACT_VERSION,
    RESOLUTION_PLANNER_VERSION,
    TARGETED_VERIFICATION_CONTRACT_VERSION,
    VerificationResolutionPlanner,
    TargetedResolutionReverifier,
)
from lecturevault.verification.semantic import (
    ConceptVerificationBackendResult,
    ConceptVerificationCandidate,
    ResourceConsistencyDecision,
    VerificationDecision,
    IndependentSemanticVerificationProcessor,
)

_fixture_path = Path(__file__).with_name("test_stage101_verification_foundation.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage103_fixture", _fixture_path)
_stage101 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage101)
_completed_note_fixture = _stage101._completed_note_fixture

_stage102_path = Path(__file__).with_name("test_stage102_semantic_verification.py")
_spec2 = importlib.util.spec_from_file_location("_lecturevault_stage103_semantic_fixture", _stage102_path)
_stage102 = importlib.util.module_from_spec(_spec2)
assert _spec2 and _spec2.loader
_spec2.loader.exec_module(_stage102)
FakeVerifier = _stage102.FakeVerifier
_add_primary = _stage102._add_primary
_config = _stage102._config


class SummaryPartialVerifier(FakeVerifier):
    def __init__(self, root: Path, *, partial_concept: str | None):
        super().__init__(root)
        self.partial_concept = partial_concept

    def verify(self, *, lecture_id, concept):
        base = super().verify(lecture_id=lecture_id, concept=concept)
        if concept.concept_id != self.partial_concept or not concept.summary_pairs:
            return base
        first = concept.summary_pairs[0].pair_id
        summary = tuple(
            VerificationDecision(
                d.target_id,
                "PARTIALLY_SUPPORTED" if d.target_id == first else d.verdict,
                "Synthetic summary overreach" if d.target_id == first else d.rationale,
            )
            for d in base.candidate.summary_verifications
        )
        candidate = ConceptVerificationCandidate(
            claim_verifications=base.candidate.claim_verifications,
            summary_verifications=summary,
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


def _processor(tmp_path, repo, backend):
    return IndependentSemanticVerificationProcessor(
        repository=repo,
        config=_config(),
        backend=backend,
        output_root=tmp_path / "verification",
    )


def _reverifier(tmp_path, repo, backend):
    return TargetedResolutionReverifier(
        repository=repo,
        config=_config(),
        backend=backend,
        verification_output_root=tmp_path / "verification",
        note_output_root=tmp_path / "notes" / "drafts",
        resolution_output_root=tmp_path / "verification_resolution",
    )


def test_stage103_schema_v13_and_resolution_tables(tmp_path: Path):
    repo, *_ = _completed_note_fixture(tmp_path)
    assert SCHEMA_VERSION == 22
    conn = sqlite3.connect(repo.db_path)
    try:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "22"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {
            "verification_resolution_runs",
            "verification_resolutions",
            "verification_resolution_overrides",
        } <= tables
    finally:
        conn.close()


def test_stage103_planner_classifies_resource_conflict_and_auto_applies_ai_omit(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    backend = FakeVerifier(
        tmp_path / "cache",
        resource_verdicts={"ACADEMIC_TREND": "PARTIALLY_SUPPORTED"},
        ai_verdicts={("ACADEMIC_TREND", "A001"): "PARTIALLY_SUPPORTED"},
    )
    source = _processor(tmp_path, repo, backend).verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    plan = VerificationResolutionPlanner(repository=repo, output_root=tmp_path / "resolution").plan(
        source_verification_run_pk=source.verification_run_pk
    )
    rows = repo.list_verification_resolutions(plan.resolution_run_pk)
    actions = {r.action for r in rows}
    assert "KEEP_HOLD" in actions
    assert "OMIT_AI_ENRICHMENT" in actions
    ai = next(r for r in rows if r.action == "OMIT_AI_ENRICHMENT")
    resource = next(r for r in rows if r.action == "KEEP_HOLD")
    assert ai.approval_state == "APPLIED" and ai.requires_human == 0
    assert resource.approval_state == "AUTO_PROPOSED" and resource.requires_human == 1
    assert plan.auto_applied_count >= 1


def test_stage103_accept_resource_conflict_reuses_all_concepts_and_yields_warning(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    source_backend = FakeVerifier(
        tmp_path / "cache-source",
        resource_verdicts={"ACADEMIC_TREND": "PARTIALLY_SUPPORTED"},
    )
    source = _processor(tmp_path, repo, source_backend).verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    planner = VerificationResolutionPlanner(repository=repo, output_root=tmp_path / "resolution")
    plan = planner.plan(source_verification_run_pk=source.verification_run_pk)
    resource = next(r for r in repo.list_verification_resolutions(plan.resolution_run_pk) if r.action == "KEEP_HOLD")
    repo.set_verification_resolution(
        resolution_pk=resource.resolution_pk,
        action="ACCEPT_RESOURCE_CONFLICT",
        approval_state="APPLIED",
    )
    backend = FakeVerifier(tmp_path / "cache-target")
    report = _reverifier(tmp_path, repo, backend).run(
        lecture_id=lecture.lecture_id,
        resolution_run_pk=plan.resolution_run_pk,
    )
    assert report.reverified_concept_count == 0
    assert report.reused_concept_count == report.concept_count
    assert report.provider_call_count == 0
    assert backend.calls == 0
    assert report.verification_note_gate_status == "READY_WITH_HELD_SECTIONS"
    assert report.final_status == "READY_WITH_WARNINGS"
    assert report.effective_held_section_count == 0
    assert report.warning_count == 1
    # Source Stage 9 note remains immutable; resolution created a new completed note revision.
    assert report.resolved_note_run_pk != note_run.note_run_pk
    assert repo.get_note_generation_run(note_run.note_run_pk).status == "COMPLETED"


def test_stage103_summary_override_reverifies_only_changed_concept(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    source_backend = SummaryPartialVerifier(tmp_path / "cache-source", partial_concept="ACADEMIC_TREND")
    source = _processor(tmp_path, repo, source_backend).verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    plan = VerificationResolutionPlanner(repository=repo, output_root=tmp_path / "resolution").plan(
        source_verification_run_pk=source.verification_run_pk
    )
    resolution = next(r for r in repo.list_verification_resolutions(plan.resolution_run_pk) if r.action == "REWRITE_SUMMARY_TO_EVIDENCE")
    repo.set_verification_resolution(
        resolution_pk=resolution.resolution_pk,
        approval_state="APPLIED",
        replacement_text="Trend is the long-term direction of data.",
        replacement_text_ko="추세는 데이터의 장기적인 방향이다.",
    )
    target_backend = FakeVerifier(tmp_path / "cache-target")
    report = _reverifier(tmp_path, repo, target_backend).run(
        lecture_id=lecture.lecture_id,
        resolution_run_pk=plan.resolution_run_pk,
    )
    assert report.reverified_concept_count == 1
    assert report.reused_concept_count == report.concept_count - 1
    assert report.provider_call_count == 1
    assert target_backend.calls == 1
    assert report.final_status == "READY"
    resolved_units = repo.list_note_summary_units(report.resolved_note_run_pk)
    assert any(u.text == "Trend is the long-term direction of data." for u in resolved_units)
    assert any(u.text == "추세는 데이터의 장기적인 방향이다." for u in resolved_units)


def test_stage103_versions_are_frozen():
    assert RESOLUTION_CONTRACT_VERSION == "stage103-verification-resolution-v1"
    assert RESOLUTION_PLANNER_VERSION == "stage103-safe-resolution-planner-v1"
    assert TARGETED_VERIFICATION_CONTRACT_VERSION == "stage103-targeted-reverification-v1"
