from __future__ import annotations

from pathlib import Path
import importlib.util

from lecturevault.config import VerificationConfig
from lecturevault.verification import semantic
from lecturevault.verification.semantic import (
    RESOURCE_RELATION_TO_VERDICT,
    SEMANTIC_CACHE_SCHEMA,
    SEMANTIC_PROMPT_VERSION,
    SEMANTIC_VERIFICATION_CONTRACT_VERSION,
    SEMANTIC_VERIFIER_VERSION,
    build_concept_verification_inputs,
)

_fixture_path = Path(__file__).with_name("test_stage101_verification_foundation.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage1022_fixture", _fixture_path)
_stage101 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage101)
_completed_note_fixture = _stage101._completed_note_fixture


def test_stage1022_versions_config_and_schema_stay_v12():
    config = VerificationConfig()
    assert SEMANTIC_VERIFICATION_CONTRACT_VERSION == "stage1022-context-aware-grounding-v3"
    assert SEMANTIC_VERIFIER_VERSION == "stage1022-context-aware-concept-verifier-v3"
    assert SEMANTIC_PROMPT_VERSION == "stage1022-context-aware-grounding-v3"
    assert SEMANTIC_CACHE_SCHEMA == "stage1022-concept-verification-cache-v3"
    assert config.prompt_version == SEMANTIC_PROMPT_VERSION
    assert config.claim_context_chars == 320


def test_stage1022_claim_payload_separates_exact_evidence_context_and_speaker_metadata(tmp_path: Path):
    repo, _, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    concepts = build_concept_verification_inputs(
        repo,
        note_run_pk=note_run.note_run_pk,
        primary_context_blocks=6,
        primary_context_excerpt_chars=1200,
        claim_context_chars=40,
    )
    forecasting = next(item for item in concepts if item.display_name_en == "Forecasting")
    claim = next(item for item in forecasting.claims if item.claim_text == "Forecasting uses past values.")
    payload = claim.prompt_payload()

    assert payload["canonical_evidence"] == [
        {"segment_id": "C0001", "excerpt": "Forecasting uses past values."}
    ]
    assert payload["lecture_metadata_evidence"] == {"speaker_role": "PROFESSOR"}
    assert len(payload["verification_context"]) == 1
    context = payload["verification_context"][0]
    assert context["segment_id"] == "C0001"
    assert "Forecasting uses past values." not in context["before"]
    assert "Forecasting uses past values." not in context["after"]
    assert "Trend" in context["before"]


def test_stage1022_context_never_crosses_canonical_segment_boundaries(tmp_path: Path):
    repo, _, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    concepts = build_concept_verification_inputs(
        repo,
        note_run_pk=note_run.note_run_pk,
        primary_context_blocks=0,
        primary_context_excerpt_chars=1200,
        claim_context_chars=10_000,
    )
    stationarity = next(item for item in concepts if item.display_name_en == "Stationarity")
    payload = stationarity.claims[0].prompt_payload()
    context = payload["verification_context"][0]
    assert "Trend is the long-term direction" not in context["before"]
    assert "Mount Google Drive" not in context["after"]


def test_stage1022_scope_taxonomy_relation_is_nonblocking_insufficient_evidence():
    assert RESOURCE_RELATION_TO_VERDICT["SCOPE_OR_TAXONOMY_DIFFERENCE"] == "INSUFFICIENT_EVIDENCE"
    assert RESOURCE_RELATION_TO_VERDICT["MATERIAL_QUALIFICATION_MISMATCH"] == "PARTIALLY_SUPPORTED"
    assert RESOURCE_RELATION_TO_VERDICT["DIRECT_CONFLICT"] == "CONTRADICTED"


def test_stage1022_prompt_distinguishes_context_metadata_and_scope_safe_resource_conflict():
    prompt = semantic._PROMPT
    assert "verification_context is neighboring Canonical transcript text" in prompt
    assert "lecture_metadata_evidence is an independent metadata channel" in prompt
    assert "SCOPE_OR_TAXONOMY_DIFFERENCE" in prompt
    assert "A broader taxonomy is NOT a direct conflict" in prompt
    assert "SAME target, scope, and conditions" in prompt
