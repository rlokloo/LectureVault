from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import importlib.util
import sqlite3

import pytest

from lecturevault.config import VerificationConfig
from lecturevault.verification.semantic import (
    AIEnrichmentVerificationInput,
    ConceptVerificationBackendResult,
    ConceptVerificationCandidate,
    IndependentSemanticVerificationProcessor,
    ResourceConsistencyDecision,
    SemanticVerificationError,
    VerificationDecision,
    build_concept_verification_inputs,
    validate_concept_verification_payload,
)
from lecturevault.verification.foundation import VerificationFoundationError


_fixture_path = Path(__file__).with_name("test_stage101_verification_foundation.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage101_semantic_fixture", _fixture_path)
_stage101 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage101)
_completed_note_fixture = _stage101._completed_note_fixture


class FakeVerifier:
    def __init__(self, root: Path, *, resource_verdicts=None, ai_verdicts=None, fail_after=None):
        self.root = root
        self.resource_verdicts = resource_verdicts or {}
        self.ai_verdicts = ai_verdicts or {}
        self.fail_after = fail_after
        self.calls = 0

    def verify(self, *, lecture_id, concept):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise SemanticVerificationError("synthetic provider failure")
        def decisions(ids, verdict="SUPPORTED"):
            return tuple(VerificationDecision(item, verdict, f"{item} checked independently") for item in ids)
        ai = tuple(
            VerificationDecision(
                item.alias,
                self.ai_verdicts.get((concept.concept_id, item.alias), "SUPPORTED"),
                f"{item.alias} independent model check",
            )
            for item in concept.ai_enrichments
        )
        resource = None
        if concept.resource_blocks:
            verdict = self.resource_verdicts.get(concept.concept_id, "INSUFFICIENT_EVIDENCE")
            relation_by_verdict = {
                "SUPPORTED": "DIRECT_AGREEMENT",
                "INSUFFICIENT_EVIDENCE": "SILENT_OR_INCOMPLETE",
                "PARTIALLY_SUPPORTED": "MATERIAL_QUALIFICATION_MISMATCH",
                "CONTRADICTED": "DIRECT_CONFLICT",
            }
            resource = ResourceConsistencyDecision(
                relation_type=relation_by_verdict[verdict],
                rationale="Exact PRIMARY blocks were checked against lecture-derived content.",
                resource_block_ids=(concept.resource_blocks[0].alias,),
            )
        candidate = ConceptVerificationCandidate(
            claim_verifications=decisions(tuple(item.claim_id for item in concept.claims)),
            summary_verifications=decisions(tuple(item.pair_id for item in concept.summary_pairs)),
            translation_verifications=decisions(tuple(item.pair_id for item in concept.summary_pairs)),
            ai_enrichment_verifications=ai,
            resource_consistency=resource,
        )
        return ConceptVerificationBackendResult(
            candidate=candidate,
            model="fake-verifier",
            prompt_version="stage1021-semantic-policy-hardening-v2",
            cache_key=f"cache-{concept.concept_id}",
            cache_path=self.root / f"{concept.concept_id}.json",
            cache_hit=False,
            request_ids=(f"req-{self.calls}",),
            provider_call_count=1,
            repair_call_count=0,
            input_tokens=100,
            output_tokens=20,
            estimated_cost_usd=0.00044,
        )


def _config() -> VerificationConfig:
    return VerificationConfig(
        provider="openai",
        model="gpt-5.6-terra",
        reasoning_effort="medium",
        cache_enabled=True,
        repair_attempts=1,
        primary_context_blocks=6,
        primary_context_excerpt_chars=1200,
        max_rationale_chars=600,
    )


def _add_primary(repo, lecture, tmp_path: Path, *, text: str = "Trend is the long-term direction of data."):
    now = "2026-09-18T00:00:00+00:00"
    resource_pk = "resource_stage102_primary"
    version_pk = "resourcever_stage102_primary"
    block_pk = "resourceblock_stage102_primary"
    conn = sqlite3.connect(repo.db_path)
    try:
        conn.execute(
            """
            INSERT INTO resources(resource_pk, course_pk, resource_type, file_path_or_url,
                                  file_name, mime_type, sha256, parse_status, indexed_at, created_at)
            VALUES (?, ?, 'LECTURE_SLIDE', ?, 'verify.pptx', 'application/vnd.openxmlformats-officedocument.presentationml.presentation', ?, 'PARSED', ?, ?)
            """,
            (resource_pk, lecture.course_pk, str(tmp_path / "verify.pptx"), "1" * 64, now, now),
        )
        conn.execute(
            """
            INSERT INTO resource_versions(version_pk, resource_pk, sha256, preserved_path,
                                          file_size, parser_name, parser_version, parse_status,
                                          parsed_artifact_path, warning_count, created_at, indexed_at)
            VALUES (?, ?, ?, ?, 100, 'fixture', 'v1', 'PARSED', ?, 0, ?, ?)
            """,
            (version_pk, resource_pk, "2" * 64, str(tmp_path / "verify-preserved.pptx"), str(tmp_path / "verify.json"), now, now),
        )
        conn.execute(
            """
            INSERT INTO resource_blocks(block_pk, version_pk, resource_pk, block_id, ordinal,
                                        block_type, locator_json, text, metadata_json, created_at)
            VALUES (?, ?, ?, 'B001', 0, 'TEXT', '{"slide": 1}', ?, '{}', ?)
            """,
            (block_pk, version_pk, resource_pk, text, now),
        )
        conn.execute(
            """
            INSERT INTO lecture_resource_bindings(binding_pk, lecture_pk, resource_pk, version_pk,
                                                  role, selected_by, created_at, updated_at)
            VALUES ('binding_stage102_primary', ?, ?, ?, 'PRIMARY', 'USER', ?, ?)
            """,
            (lecture.lecture_pk, resource_pk, version_pk, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return resource_pk, version_pk, block_pk


def _processor(tmp_path, repo, backend):
    return IndependentSemanticVerificationProcessor(
        repository=repo,
        config=_config(),
        backend=backend,
        output_root=tmp_path / "verification",
    )


def test_stage102_inputs_preserve_korean_and_mixed_claims_and_exact_primary_version(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    resource_pk, version_pk, block_pk = _add_primary(repo, lecture, tmp_path)
    concepts = build_concept_verification_inputs(
        repo,
        note_run_pk=note_run.note_run_pk,
        primary_context_blocks=6,
        primary_context_excerpt_chars=1200,
    )
    languages = {claim.source_language for concept in concepts for claim in concept.claims}
    assert {"en", "ko", "mixed"} <= languages
    trend = next(item for item in concepts if item.display_name_en == "Trend")
    assert trend.resource_blocks
    rb = trend.resource_blocks[0]
    assert (rb.resource_pk, rb.version_pk, rb.block_pk) == (resource_pk, version_pk, block_pk)
    assert rb.alias == "R001"


def test_stage102_output_validation_requires_exact_target_coverage_and_resource_aliases(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    concept = next(
        item
        for item in build_concept_verification_inputs(
            repo, note_run_pk=note_run.note_run_pk,
            primary_context_blocks=6, primary_context_excerpt_chars=1200,
        )
        if item.display_name_en == "Trend"
    )
    payload = {
        "claim_verifications": [],
        "summary_verifications": [
            {"target_id": p.pair_id, "verdict": "SUPPORTED", "rationale": "grounded"}
            for p in concept.summary_pairs
        ],
        "translation_verifications": [
            {"target_id": p.pair_id, "verdict": "SUPPORTED", "rationale": "aligned"}
            for p in concept.summary_pairs
        ],
        "ai_enrichment_verifications": [
            {"target_id": a.alias, "verdict": "SUPPORTED", "rationale": "sound"}
            for a in concept.ai_enrichments
        ],
        "resource_consistency": [
            {"relation_type": "DIRECT_AGREEMENT", "rationale": "consistent", "resource_block_ids": ["R999"]}
        ],
    }
    with pytest.raises(SemanticVerificationError, match="coverage incomplete"):
        validate_concept_verification_payload(payload, concept=concept, max_rationale_chars=600)
    payload["claim_verifications"] = [
        {"target_id": c.claim_id, "verdict": "SUPPORTED", "rationale": "grounded"}
        for c in concept.claims
    ]
    with pytest.raises(SemanticVerificationError, match="Unknown resource_block_id"):
        validate_concept_verification_payload(payload, concept=concept, max_rationale_chars=600)


def test_stage102_supported_verification_persists_complete_results_and_ready_gate(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    backend = FakeVerifier(tmp_path / "cache")
    report = _processor(tmp_path, repo, backend).verify(
        lecture_id=lecture.lecture_id,
        note_run_pk=note_run.note_run_pk,
    )
    assert report.concept_count == 5
    assert report.claim_verification_count == 6
    assert report.summary_verification_count == 5
    assert report.translation_verification_count == 5
    assert report.ai_enrichment_verification_count == 3
    assert report.resource_consistency_count >= 1
    assert report.note_gate_status == "READY"
    assert report.held_section_count == 0
    assert report.provider_call_count == 5
    assert report.input_tokens == 500
    assert report.output_tokens == 100
    assert report.reused is False
    assert report.report_path.is_file() and report.gate_path.is_file()
    # Resource INSUFFICIENT_EVIDENCE is informational, not a publication blocker.
    resource_results = [
        r for r in repo.list_verification_results(report.verification_run_pk)
        if r.dimension == "RESOURCE_CONSISTENCY"
    ]
    assert resource_results
    assert all(r.verdict == "INSUFFICIENT_EVIDENCE" and r.severity == "INFO" for r in resource_results)


def test_stage102_resource_conflict_holds_section_without_rewriting_grounded_claim(tmp_path: Path):
    repo, lecture, _, _, _, claims, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path, text="Trend is not a long-term direction.")
    before = [asdict(c) for c in repo.list_atomic_claims(note_run.claim_run_pk)]
    backend = FakeVerifier(
        tmp_path / "cache",
        resource_verdicts={"ACADEMIC_TREND": "CONTRADICTED"},
    )
    report = _processor(tmp_path, repo, backend).verify(
        lecture_id=lecture.lecture_id,
        note_run_pk=note_run.note_run_pk,
    )
    assert report.note_gate_status == "READY_WITH_HELD_SECTIONS"
    assert report.held_section_count == 1
    trend_claim = next(c for c in claims if c.claim_id == "C0001-001")
    claim_result = next(
        r for r in repo.list_verification_results(report.verification_run_pk)
        if r.target_pk == trend_claim.claim_pk and r.dimension == "CLAIM_GROUNDING"
    )
    assert claim_result.verdict == "SUPPORTED"
    resource_result = next(
        r for r in repo.list_verification_results(report.verification_run_pk)
        if r.dimension == "RESOURCE_CONSISTENCY" and r.verdict == "CONTRADICTED"
    )
    evidence = [
        e for e in repo.list_verification_evidence(report.verification_run_pk)
        if e.result_pk == resource_result.result_pk
    ]
    assert any(e.source_type == "PRIMARY_RESOURCE_BLOCK" for e in evidence)
    assert [asdict(c) for c in repo.list_atomic_claims(note_run.claim_run_pk)] == before


def test_stage102_ai_failure_omits_enrichment_without_holding_section(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    concepts = build_concept_verification_inputs(
        repo, note_run_pk=note_run.note_run_pk,
        primary_context_blocks=0, primary_context_excerpt_chars=1200,
    )
    trend = next(item for item in concepts if item.concept_id == "ACADEMIC_TREND")
    assert trend.ai_enrichments
    backend = FakeVerifier(
        tmp_path / "cache",
        ai_verdicts={(trend.concept_id, trend.ai_enrichments[0].alias): "CONTRADICTED"},
    )
    report = _processor(tmp_path, repo, backend).verify(
        lecture_id=lecture.lecture_id,
        note_run_pk=note_run.note_run_pk,
    )
    assert report.note_gate_status == "READY"
    assert report.held_section_count == 0
    assert report.omitted_ai_enrichment_count == 1


def test_stage102_provider_failure_leaves_no_partial_verification_results(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    backend = FakeVerifier(tmp_path / "cache", fail_after=2)
    with pytest.raises(SemanticVerificationError, match="synthetic provider failure"):
        _processor(tmp_path, repo, backend).verify(
            lecture_id=lecture.lecture_id,
            note_run_pk=note_run.note_run_pk,
        )
    conn = sqlite3.connect(repo.db_path)
    try:
        run = conn.execute(
            "SELECT verification_run_pk, status FROM verification_runs ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        assert run and run[1] == "PREPARED"
        assert conn.execute(
            "SELECT COUNT(*) FROM verification_results WHERE verification_run_pk = ?", (run[0],)
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM verification_evidence WHERE verification_run_pk = ?", (run[0],)
        ).fetchone()[0] == 0
    finally:
        conn.close()


def test_stage102_completed_run_reuses_artifacts_without_backend_calls(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    backend = FakeVerifier(tmp_path / "cache")
    processor = _processor(tmp_path, repo, backend)
    first = processor.verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    assert first.reused is False
    assert backend.calls == 5
    second = processor.verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    assert second.reused is True
    assert second.verification_run_pk == first.verification_run_pk
    assert backend.calls == 5
    assert second.provider_call_count == 0
    assert second.input_tokens == 0
    assert second.output_tokens == 0
    assert second.estimated_cost_usd == 0.0
    assert second.source_provider_call_count == 5
    assert second.source_input_tokens == 500
    assert second.source_output_tokens == 100


def test_stage102_completed_reuse_detects_verification_artifact_tampering(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    processor = _processor(tmp_path, repo, FakeVerifier(tmp_path / "cache"))
    first = processor.verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    first.preview_path.write_text(first.preview_path.read_text(encoding="utf-8") + "tamper\n", encoding="utf-8")
    with pytest.raises(VerificationFoundationError, match="missing or has been modified"):
        processor.verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
