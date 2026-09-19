from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import importlib.util
import json

import pytest

from lecturevault.config import NoteSynthesisConfig
from lecturevault.db.schema import SCHEMA_VERSION
from lecturevault.notes.synthesis import (
    BilingualNoteSynthesisProcessor,
    ClaimCoverageCandidate,
    ConceptSynthesisBackendResult,
    ConceptSynthesisCandidate,
    NoteSynthesisError,
    OpenAINoteSynthesizer,
    SummaryPairCandidate,
    build_concept_synthesis_inputs,
    validate_concept_synthesis_payload,
)


# Reuse the already-audited Stage 9.1 synthetic Stage 8 fixture without duplicating
# hundreds of lines of setup. Loading by file path works on Windows/Linux pytest.
_fixture_path = Path(__file__).with_name("test_stage91_note_foundation.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage91_fixture", _fixture_path)
_stage91 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage91)
_stage8_fixture = _stage91._stage8_fixture


def _config(**overrides) -> NoteSynthesisConfig:
    values = dict(
        provider="openai",
        model="gpt-5.6-terra",
        reasoning_effort="medium",
        prompt_version="stage92-grounded-bilingual-note-v1",
        cache_enabled=True,
        repair_attempts=1,
        max_summary_pairs_per_concept=6,
        max_ai_enrichments_per_concept=3,
        input_price_per_million_usd=2.0,
        output_price_per_million_usd=12.0,
        pricing_version="2026-09-17",
    )
    values.update(overrides)
    return NoteSynthesisConfig(**values)


_KO_TITLES = {
    "ACADEMIC_TREND": "추세",
    "ACADEMIC_STATIONARITY": "정상성",
    "ACADEMIC_FORECASTING": "시계열 예측",
    "LAB_PROCEDURE_GOOGLE_DRIVE": "Google Drive 접근",
    "ADMINISTRATIVE_ASSIGNMENT_DEADLINE": "과제 마감일",
}


class FakeBackend:
    def __init__(self):
        self.calls: list[str] = []

    def synthesize(self, *, lecture_id: str, concept):
        self.calls.append(concept.concept_id)
        claim_ids = tuple(claim.claim_id for claim in concept.claims)
        unit_type = "STEP" if concept.concept_class == "LAB_PROCEDURE" else "BULLET"
        if concept.concept_id == "ACADEMIC_STATIONARITY":
            en = "Stationarity means that the mean and variance remain constant over time."
            ko = "정상성은 평균과 분산이 시간에 따라 일정하게 유지되는 성질을 의미한다."
        elif concept.concept_id == "ACADEMIC_FORECASTING":
            en = "Forecasting uses past values to predict future values."
            ko = "예측은 과거 값을 사용하여 미래 값을 예측한다."
        else:
            en = f"Grounded summary for {concept.display_name_en}."
            ko = f"{_KO_TITLES[concept.concept_id]}에 대한 강의 요약이다."
        candidate = ConceptSynthesisCandidate(
            display_name_ko=_KO_TITLES[concept.concept_id],
            summary_pairs=(SummaryPairCandidate(unit_type, en, ko, claim_ids),),
            claim_coverage=tuple(
                ClaimCoverageCandidate(claim_id, "USED_IN_SUMMARY") for claim_id in claim_ids
            ),
            ai_enrichments_ko=("AI가 제공하는 짧은 추가 설명이다.",)
            if concept.concept_class == "ACADEMIC"
            else (),
        )
        return ConceptSynthesisBackendResult(
            candidate=candidate,
            model="fake-model",
            prompt_version="stage92-grounded-bilingual-note-v1",
            cache_key=f"cache-{concept.concept_id}",
            cache_path=Path(f"{concept.concept_id}.json"),
            cache_hit=False,
            request_ids=(f"req-{concept.concept_id}",),
            provider_call_count=1,
            repair_call_count=0,
            input_tokens=10,
            output_tokens=5,
            estimated_cost_usd=0.001,
        )


def test_stage92_processor_multilingual_grounding_and_completed_reuse(tmp_path: Path):
    assert SCHEMA_VERSION == 15
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    backend = FakeBackend()
    processor = BilingualNoteSynthesisProcessor(
        repository=repo,
        config=_config(),
        backend=backend,
        output_root=tmp_path / "notes" / "drafts",
    )
    first = processor.generate(
        lecture_id=lecture.lecture_id,
        claim_run_pk=claim_run.run_pk,
        grouping_run_pk=grouping_run.grouping_run_pk,
    )
    assert first.reused is False
    assert first.section_count == 5
    assert first.claim_count == 6
    assert first.summary_pair_count == 5
    assert first.provider_call_count == 5
    assert first.repair_call_count == 0
    assert len(backend.calls) == 5

    sections = {row.concept_id: row for row in repo.list_note_concept_sections(first.note_run_pk)}
    units = repo.list_note_summary_units(first.note_run_pk)
    links = repo.list_note_summary_unit_claims(first.note_run_pk)
    claims_by_pk = {claim.claim_pk: claim for claim in claims}
    unit_support = {}
    for link in links:
        unit_support.setdefault(link.summary_unit_pk, set()).add(claims_by_pk[link.claim_pk].claim_id)

    # Korean-only source claim still grounds BOTH EN and KO output.
    stationarity = sections["ACADEMIC_STATIONARITY"]
    stationarity_units = [u for u in units if u.section_pk == stationarity.section_pk]
    assert {u.language for u in stationarity_units} == {"EN", "KO"}
    assert {tuple(sorted(unit_support[u.summary_unit_pk])) for u in stationarity_units} == {
        ("C0002-001",)
    }

    # Mixed EN/KO concept uses the exact same two source claims for both languages.
    forecasting = sections["ACADEMIC_FORECASTING"]
    forecasting_units = [u for u in units if u.section_pk == forecasting.section_pk]
    expected = ("C0001-002", "C0002-002")
    assert {tuple(sorted(unit_support[u.summary_unit_pk])) for u in forecasting_units} == {expected}

    # AI enrichment is isolated to academic sections in v1.
    enrich = repo.list_note_ai_enrichments(first.note_run_pk)
    enrich_sections = {e.section_pk for e in enrich}
    academic_section_pks = {
        section.section_pk for section in sections.values() if section.concept_class == "ACADEMIC"
    }
    assert enrich_sections == academic_section_pks

    preview = first.preview_path.read_text(encoding="utf-8")
    assert "00:00–00:30 · C0001" in preview
    assert "00:20–00:50 · C0002" in preview
    assert "00:00–00:50" not in preview
    assert "Chunk-level evidence ranges; not exact sentence timestamps." in preview

    second = processor.generate(
        lecture_id=lecture.lecture_id,
        claim_run_pk=claim_run.run_pk,
        grouping_run_pk=grouping_run.grouping_run_pk,
    )
    assert second.reused is True
    assert second.note_run_pk == first.note_run_pk
    assert second.provider_call_count == 0
    assert second.input_tokens == 0
    assert second.output_tokens == 0
    assert second.estimated_cost_usd == 0.0
    assert len(backend.calls) == 5


def test_stage92_validator_rejects_incomplete_or_cross_concept_coverage(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    concept = build_concept_synthesis_inputs(repo, grouping_run_pk=grouping_run.grouping_run_pk)[0]
    valid_id = concept.claims[0].claim_id
    with pytest.raises(NoteSynthesisError, match="outside concept"):
        validate_concept_synthesis_payload(
            {
                "display_name_ko": "추세",
                "summary_pairs": [{
                    "unit_type": "BULLET",
                    "en_text": "x",
                    "ko_text": "y",
                    "supporting_claim_ids": ["INVENTED"],
                }],
                "claim_coverage": [{"claim_id": valid_id, "status": "SUPPORTING_ONLY"}],
                "ai_enrichments_ko": ["추가 설명"],
            },
            concept=concept,
            max_summary_pairs=6,
            max_ai_enrichments=3,
        )

    with pytest.raises(NoteSynthesisError, match="USED_IN_SUMMARY"):
        validate_concept_synthesis_payload(
            {
                "display_name_ko": "추세",
                "summary_pairs": [{
                    "unit_type": "BULLET",
                    "en_text": "Trend summary.",
                    "ko_text": "추세 요약.",
                    "supporting_claim_ids": [valid_id],
                }],
                "claim_coverage": [{"claim_id": valid_id, "status": "SUPPORTING_ONLY"}],
                "ai_enrichments_ko": ["추가 설명"],
            },
            concept=concept,
            max_summary_pairs=6,
            max_ai_enrichments=3,
        )


def test_stage92_validator_rejects_ai_enrichment_for_lab(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    concepts = build_concept_synthesis_inputs(repo, grouping_run_pk=grouping_run.grouping_run_pk)
    concept = next(c for c in concepts if c.concept_class == "LAB_PROCEDURE")
    cid = concept.claims[0].claim_id
    with pytest.raises(NoteSynthesisError, match="must not contain AI enrichment"):
        validate_concept_synthesis_payload(
            {
                "display_name_ko": "Google Drive 접근",
                "summary_pairs": [{
                    "unit_type": "STEP",
                    "en_text": "Mount Google Drive.",
                    "ko_text": "Google Drive를 마운트한다.",
                    "supporting_claim_ids": [cid],
                }],
                "claim_coverage": [{"claim_id": cid, "status": "USED_IN_SUMMARY"}],
                "ai_enrichments_ko": ["금지된 설명"],
            },
            concept=concept,
            max_summary_pairs=6,
            max_ai_enrichments=3,
        )


class _FakeResponses:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        payload = self.payloads.pop(0)
        return SimpleNamespace(
            id=f"resp_{self.calls}",
            output_text=json.dumps(payload, ensure_ascii=False),
            usage=SimpleNamespace(input_tokens=100, output_tokens=50),
        )


class _FakeClient:
    def __init__(self, payloads):
        self.responses = _FakeResponses(payloads)


def test_stage92_openai_backend_repairs_once_then_caches(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    concept = build_concept_synthesis_inputs(repo, grouping_run_pk=grouping_run.grouping_run_pk)[0]
    cid = concept.claims[0].claim_id
    invalid = {
        "display_name_ko": "추세",
        "summary_pairs": [{
            "unit_type": "BULLET", "en_text": "Trend.", "ko_text": "추세.",
            "supporting_claim_ids": [cid],
        }],
        "claim_coverage": [{"claim_id": cid, "status": "SUPPORTING_ONLY"}],
        "ai_enrichments_ko": ["추가 설명"],
    }
    valid = {
        "display_name_ko": "추세",
        "summary_pairs": [{
            "unit_type": "BULLET", "en_text": "Trend is the long-term direction.",
            "ko_text": "추세는 장기적인 방향을 의미한다.", "supporting_claim_ids": [cid],
        }],
        "claim_coverage": [{"claim_id": cid, "status": "USED_IN_SUMMARY"}],
        "ai_enrichments_ko": ["추세는 장기적인 흐름을 파악할 때 유용한 개념이다."],
    }
    client = _FakeClient([invalid, valid])
    backend = OpenAINoteSynthesizer(
        config=_config(), cache_dir=tmp_path / "cache", client=client,
    )
    result = backend.synthesize(lecture_id=lecture.lecture_id, concept=concept)
    assert result.provider_call_count == 2
    assert result.repair_call_count == 1
    assert result.input_tokens == 200
    assert result.output_tokens == 100
    assert client.responses.calls == 2

    cached = backend.synthesize(lecture_id=lecture.lecture_id, concept=concept)
    assert cached.cache_hit is True
    assert cached.provider_call_count == 0
    assert cached.repair_call_count == 0
    assert cached.input_tokens == 0
    assert cached.output_tokens == 0
    assert cached.cached_source_provider_call_count == 2
    assert cached.cached_source_repair_call_count == 1
    assert client.responses.calls == 2


def test_stage92_concept_inputs_preserve_source_languages(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    concepts = {c.concept_id: c for c in build_concept_synthesis_inputs(repo, grouping_run_pk=grouping_run.grouping_run_pk)}
    assert concepts["ACADEMIC_STATIONARITY"].source_languages == ("ko",)
    assert concepts["ACADEMIC_FORECASTING"].source_languages == ("en", "ko")
    assert concepts["LAB_PROCEDURE_GOOGLE_DRIVE"].source_languages == ("mixed",)

class FailingBackend(FakeBackend):
    def synthesize(self, *, lecture_id: str, concept):
        if len(self.calls) >= 2:
            raise NoteSynthesisError("synthetic provider failure")
        return super().synthesize(lecture_id=lecture_id, concept=concept)


def test_stage92_provider_failure_leaves_no_partial_note_rows(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    backend = FailingBackend()
    processor = BilingualNoteSynthesisProcessor(
        repository=repo,
        config=_config(),
        backend=backend,
        output_root=tmp_path / "notes" / "drafts",
    )
    with pytest.raises(NoteSynthesisError, match="synthetic provider failure"):
        processor.generate(
            lecture_id=lecture.lecture_id,
            claim_run_pk=claim_run.run_pk,
            grouping_run_pk=grouping_run.grouping_run_pk,
        )

    # The run identity may be PREPARED, but API failure happens before any note rows are persisted.
    import sqlite3
    conn = sqlite3.connect(repo.db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM note_generation_runs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM note_concept_sections").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM note_summary_units").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM note_claim_coverage").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM note_ai_enrichments").fetchone()[0] == 0
    finally:
        conn.close()
