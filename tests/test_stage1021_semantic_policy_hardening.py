from __future__ import annotations

from pathlib import Path
import importlib.util

import pytest

from lecturevault.config import VerificationConfig
from lecturevault.verification import semantic
from lecturevault.verification.semantic import (
    RESOURCE_RELATION_TO_VERDICT,
    SEMANTIC_PROMPT_VERSION,
    SEMANTIC_VERIFICATION_CONTRACT_VERSION,
    SEMANTIC_VERIFIER_VERSION,
    SemanticVerificationError,
    build_concept_verification_inputs,
    validate_concept_verification_payload,
)


_fixture_path = Path(__file__).with_name("test_stage102_semantic_verification.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage1021_fixture", _fixture_path)
_stage102 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage102)
_completed_note_fixture = _stage102._completed_note_fixture
_add_primary = _stage102._add_primary
_processor = _stage102._processor
FakeVerifier = _stage102.FakeVerifier


def _payload(concept, *, relation_type: str):
    return {
        "claim_verifications": [
            {"target_id": c.claim_id, "verdict": "SUPPORTED", "rationale": "grounded"}
            for c in concept.claims
        ],
        "summary_verifications": [
            {"target_id": p.pair_id, "verdict": "SUPPORTED", "rationale": "entailed"}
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
            {
                "relation_type": relation_type,
                "rationale": "resource relation classified explicitly",
                "resource_block_ids": [concept.resource_blocks[0].alias],
            }
        ],
    }


def test_stage1021_versions_and_default_prompt_remain_at_least_hardened():
    config = VerificationConfig()
    assert SEMANTIC_VERIFICATION_CONTRACT_VERSION.startswith("stage102")
    assert SEMANTIC_VERIFIER_VERSION.startswith("stage102")
    assert SEMANTIC_PROMPT_VERSION.startswith("stage102")
    assert config.prompt_version == SEMANTIC_PROMPT_VERSION


def test_stage1021_resource_relation_type_deterministically_maps_to_verdict(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    concept = next(
        item
        for item in build_concept_verification_inputs(
            repo,
            note_run_pk=note_run.note_run_pk,
            primary_context_blocks=6,
            primary_context_excerpt_chars=1200,
        )
        if item.display_name_en == "Trend"
    )

    for relation_type, expected_verdict in RESOURCE_RELATION_TO_VERDICT.items():
        candidate = validate_concept_verification_payload(
            _payload(concept, relation_type=relation_type),
            concept=concept,
            max_rationale_chars=600,
        )
        assert candidate.resource_consistency is not None
        assert candidate.resource_consistency.relation_type == relation_type
        assert candidate.resource_consistency.verdict == expected_verdict


def test_stage1021_resource_relation_rejects_unstructured_partial_semantics(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    concept = next(
        item
        for item in build_concept_verification_inputs(
            repo,
            note_run_pk=note_run.note_run_pk,
            primary_context_blocks=6,
            primary_context_excerpt_chars=1200,
        )
        if item.display_name_en == "Trend"
    )
    payload = _payload(concept, relation_type="SILENT_OR_INCOMPLETE")
    payload["resource_consistency"][0]["relation_type"] = "PARTIAL_COVERAGE"
    with pytest.raises(SemanticVerificationError, match="Unsupported resource relation_type"):
        validate_concept_verification_payload(
            payload,
            concept=concept,
            max_rationale_chars=600,
        )


def test_stage1021_material_qualification_mismatch_blocks_but_silence_does_not(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)

    silence = _processor(tmp_path / "silence", repo, FakeVerifier(tmp_path / "cache-silence")).verify(
        lecture_id=lecture.lecture_id,
        note_run_pk=note_run.note_run_pk,
    )
    assert silence.note_gate_status == "READY"
    assert silence.held_section_count == 0

    # Use a fresh fixture because completed-run reuse is keyed by the semantic contract/input.
    repo2, lecture2, _, _, _, _, _, note_run2, _ = _completed_note_fixture(tmp_path / "mismatch")
    _add_primary(repo2, lecture2, tmp_path / "mismatch")
    mismatch = _processor(
        tmp_path / "mismatch",
        repo2,
        FakeVerifier(
            tmp_path / "cache-mismatch",
            resource_verdicts={"ACADEMIC_TREND": "PARTIALLY_SUPPORTED"},
        ),
    ).verify(
        lecture_id=lecture2.lecture_id,
        note_run_pk=note_run2.note_run_pk,
    )
    assert mismatch.note_gate_status == "READY_WITH_HELD_SECTIONS"
    assert mismatch.held_section_count == 1


def test_stage1021_prompt_contract_distinguishes_silence_entailment_and_added_attribution():
    prompt = semantic._PROMPT
    assert "Resource silence is NOT partial support" in prompt
    assert "SILENT_OR_INCOMPLETE" in prompt
    assert "MATERIAL_QUALIFICATION_MISMATCH" in prompt
    assert "conservative logical entailments" in prompt
    assert "the model has two coefficients" in prompt
    assert "added actor/context" in prompt
