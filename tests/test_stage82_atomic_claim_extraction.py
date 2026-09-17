from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from lecturevault.config import ClaimExtractionConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.knowledge.extraction import (
    AtomicClaimCandidate,
    AtomicClaimExtractionProcessor,
    CLAIM_ARTIFACT_SCHEMA,
    CLAIM_EXTRACTION_CONTRACT_VERSION,
    CLAIM_EXTRACTOR_VERSION,
    ClaimExtractionError,
    OpenAIAtomicClaimExtractor,
    ResourceContextReference,
    SegmentExtractionResult,
)


def _course() -> CourseConfig:
    return CourseConfig(
        code="TSDA",
        slug="time_series_data_analysis",
        term="2026F",
        name_ko="시계열",
        name_en="Time Series",
        professor_id="N",
        lectures_per_week=2,
        default_duration_min=120,
        total_weeks=15,
        current_week=3,
    )


def _write_canonical(tmp_path: Path, *, lecture, raw_segments, pending_pk: str):
    texts = [segment.text for segment in raw_segments]
    whole = "\n".join(texts)
    text_sha = hashlib.sha256(whole.encode("utf-8")).hexdigest()
    root = tmp_path / "canonical_v0001"
    root.mkdir()
    (root / "canonical_transcript.txt").write_bytes(whole.encode("utf-8"))
    payload = {
        "schema_version": "stage751-canonical-artifact-v1",
        "artifact_kind": "CANONICAL_TRANSCRIPT",
        "purpose": "SYSTEM_CANONICAL_TRANSCRIPT",
        "gold_reference": False,
        "human_verified_reference": False,
        "lecture_id": lecture.lecture_id,
        "lecture_pk": lecture.lecture_pk,
        "version_number": 1,
        "source_transcript_level": "RAW",
        "producer_version": "stage751-canonical-v1",
        "segment_count": 2,
        "segments": [
            {
                "segment_pk": raw_segments[0].segment_pk,
                "segment_id": "C0001",
                "start_sec": 0.0,
                "end_sec": 30.0,
                "language": "en",
                "raw_text": texts[0],
                "canonical_text": texts[0],
                "pending_ambiguity_pks": [],
                "raw_preserving_ambiguity_pks": [],
            },
            {
                "segment_pk": raw_segments[1].segment_pk,
                "segment_id": "C0002",
                "start_sec": 20.0,
                "end_sec": 50.0,
                "language": "en",
                "raw_text": texts[1],
                "canonical_text": texts[1],
                "pending_ambiguity_pks": [pending_pk],
                "raw_preserving_ambiguity_pks": [pending_pk],
            },
        ],
        "text_artifact_file": "canonical_transcript.txt",
        "text_sha256": text_sha,
        "text": whole,
    }
    data = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    artifact = root / "canonical_transcript.json"
    artifact.write_bytes(data)
    return artifact, hashlib.sha256(data).hexdigest(), text_sha


def _fixture(tmp_path: Path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    cfg = _course()
    course = repo.ensure_course(cfg)
    lecture, _ = repo.create_lecture(
        course_code=cfg.code,
        term=cfg.term,
        lecture_sequence=1,
        lecture_date=date(2026, 9, 10),
    )
    raw = repo.replace_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
        segments=[
            {
                "segment_id": "C0001",
                "start_sec": 0.0,
                "end_sec": 30.0,
                "text": "A time series is ordered over time. Fit the model on the training set. Shared overlap claim.",
                "language": "en",
            },
            {
                "segment_id": "C0002",
                "start_sec": 20.0,
                "end_sec": 50.0,
                "text": "Shared overlap claim. The metric is RMSE. The code is ADL.",
                "language": "en",
            },
        ],
    )
    raw2 = raw[1].text
    start = raw2.index("ADL")
    ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture.lecture_pk,
        segment_pk=raw[1].segment_pk,
        raw_start_char=start,
        raw_end_char=start + 3,
        raw_text="ADL",
        ambiguity_type="ACRONYM",
        detection_method="FUZZY",
        detector_version="stage77-detector-v4",
        detection_score=0.9,
    )

    resource = repo.ensure_resource(
        course_pk=course.course_pk,
        resource_type="LAB_PRACTICE",
        file_path_or_url=str(tmp_path / "lab.pptx"),
        file_name="lab.pptx",
        mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        sha256="d" * 64,
        parse_status="PARSED",
    )
    version = repo.create_resource_version(
        resource_pk=resource.resource_pk,
        sha256="d" * 64,
        preserved_path=None,
        file_size=123,
        parser_name="fixture",
        parser_version="stage5-v1",
        parse_status="PARSED",
        parsed_artifact_path=None,
        warning_count=0,
        indexed_at=None,
    )
    block = repo.replace_resource_blocks(
        version_pk=version.version_pk,
        resource_pk=resource.resource_pk,
        blocks=[{
            "block_id": "slide-1",
            "ordinal": 0,
            "block_type": "SLIDE_TEXT",
            "locator": {"slide": 1},
            "text": "RMSE is a metric in this lab. A resource-only statement.",
            "metadata": {},
        }],
    )[0]
    repo.upsert_lecture_resource_binding(
        lecture_pk=lecture.lecture_pk,
        resource_pk=resource.resource_pk,
        version_pk=version.version_pk,
        role="PRIMARY",
        selected_by="USER",
    )

    artifact, artifact_sha, _ = _write_canonical(
        tmp_path,
        lecture=lecture,
        raw_segments=raw,
        pending_pk=ambiguity.ambiguity_pk,
    )
    canonical = repo.create_golden_transcript_version(
        lecture_pk=lecture.lecture_pk,
        raw_snapshot_hash="a" * 64,
        resolution_snapshot_hash="b" * 64,
        artifact_path=artifact,
        sha256=artifact_sha,
        producer_version="stage751-canonical-v1",
    )
    return repo, lecture, canonical, ambiguity, block, version


class FakeBackend:
    def __init__(self, block_pk: str):
        self.calls = 0
        self.block_pk = block_pk

    def extract_segment(self, **kwargs):
        self.calls += 1
        segment_id = kwargs["segment_id"]
        if segment_id == "C0001":
            candidates = (
                AtomicClaimCandidate(
                    claim_text="The model is fit on the training set.",
                    claim_category="PROCEDURE",
                    evidence_excerpt="Fit the model on the training set.",
                    source_language="en",
                    concept_key="model fitting",
                    resource_context=(),
                ),
                AtomicClaimCandidate(
                    claim_text="The shared overlap claim is stated.",
                    claim_category="OTHER",
                    evidence_excerpt="Shared overlap claim.",
                    source_language="en",
                    concept_key="overlap",
                    resource_context=(),
                ),
                # This text exists only in PRIMARY material, not in Canonical.
                AtomicClaimCandidate(
                    claim_text="A resource-only statement is made.",
                    claim_category="OTHER",
                    evidence_excerpt="A resource-only statement.",
                    source_language="en",
                    concept_key="resource only",
                    resource_context=(ResourceContextReference(
                        block_pk=self.block_pk,
                        excerpt="A resource-only statement.",
                    ),),
                ),
            )
        else:
            candidates = (
                AtomicClaimCandidate(
                    claim_text="The shared overlap claim is stated.",
                    claim_category="OTHER",
                    evidence_excerpt="Shared overlap claim.",
                    source_language="en",
                    concept_key="overlap",
                    resource_context=(),
                ),
                AtomicClaimCandidate(
                    claim_text="RMSE is the metric.",
                    claim_category="RESULT",
                    evidence_excerpt="The metric is RMSE.",
                    source_language="en",
                    concept_key="RMSE",
                    resource_context=(ResourceContextReference(
                        block_pk=self.block_pk,
                        excerpt="RMSE is a metric in this lab.",
                    ),),
                ),
                AtomicClaimCandidate(
                    claim_text="The code is ADL.",
                    claim_category="EXPLANATION",
                    evidence_excerpt="The code is ADL.",
                    source_language="en",
                    concept_key="code identifier",
                    resource_context=(),
                ),
            )
        return SegmentExtractionResult(
            segment_id=segment_id,
            candidates=candidates,
            model="fake-model",
            prompt_version="fixture-prompt",
            cache_key=f"cache-{segment_id}",
            cache_path=Path(f"/tmp/{segment_id}.json"),
            cache_hit=False,
            request_id=f"req-{segment_id}",
            input_tokens=100,
            output_tokens=50,
            estimated_cost_usd=0.001,
        )


def _processor(tmp_path: Path, repo, backend):
    config = ClaimExtractionConfig(
        model="gpt-5.6-terra",
        cache_enabled=True,
        max_claims_per_segment=24,
        primary_context_blocks=6,
        primary_context_excerpt_chars=900,
    )
    return AtomicClaimExtractionProcessor(
        repository=repo,
        config=config,
        backend=backend,
        output_root=tmp_path / "claims",
    )


def test_stage82_processor_grounding_resource_separation_ambiguity_and_overlap(tmp_path: Path):
    assert SCHEMA_VERSION == 11
    repo, lecture, canonical, ambiguity, block, version = _fixture(tmp_path)
    backend = FakeBackend(block.block_pk)
    report = _processor(tmp_path, repo, backend).extract(
        lecture_id=lecture.lecture_id,
        canonical_pk=canonical.golden_pk,
        speaker_role="TA",
        speaker_label="Lab TA",
    )

    assert report.contract_version == CLAIM_EXTRACTION_CONTRACT_VERSION
    assert report.extractor_version == CLAIM_EXTRACTOR_VERSION
    assert report.claim_count == 5
    assert report.extracted_count == 4
    assert report.uncertain_count == 1
    assert report.overlap_duplicate_count == 1
    assert report.rejected_count == 1
    assert backend.calls == 2

    claims = repo.list_atomic_claims(report.run_pk)
    by_text = {item.claim_text: item for item in claims}
    assert "A resource-only statement is made." not in by_text
    assert by_text["The code is ADL."].claim_status == "UNCERTAIN"
    assert ambiguity.ambiguity_pk in (by_text["The code is ADL."].uncertainty_reason or "")
    deps = repo.list_claim_ambiguity_dependencies(by_text["The code is ADL."].claim_pk)
    assert len(deps) == 1
    assert deps[0].ambiguity_pk == ambiguity.ambiguity_pk
    assert deps[0].dependency_type == "MEANING_CRITICAL"
    relations = repo.list_claim_relations(report.run_pk)
    assert len(relations) == 1
    assert relations[0].relation_type == "OVERLAP_DUPLICATE_OF"
    assert all(item.speaker_role == "TA" for item in claims)

    rmse = by_text["RMSE is the metric."]
    evidence = repo.list_claim_evidence_spans(rmse.claim_pk)
    assert len([item for item in evidence if item.evidence_role == "CLAIM_SUPPORT"]) == 1
    resource_ev = [item for item in evidence if item.evidence_role == "RESOURCE_CONTEXT"]
    assert len(resource_ev) == 1
    assert resource_ev[0].source_type == "PRIMARY_RESOURCE"
    assert resource_ev[0].version_pk == version.version_pk
    assert resource_ev[0].block_pk == block.block_pk

    payload = json.loads(report.artifact_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == CLAIM_ARTIFACT_SCHEMA
    assert payload["summary"]["rejected_count"] == 1
    assert "UNLOCATABLE_TRANSCRIPT_EXCERPT" in payload["rejected_candidates"][0]["reason"]
    assert payload["prompt_sha256"]
    assert payload["output_schema_sha256"]


def test_stage82_exact_completed_run_reuses_artifact_without_new_provider_calls(tmp_path: Path):
    repo, lecture, canonical, _, block, _ = _fixture(tmp_path)
    backend = FakeBackend(block.block_pk)
    processor = _processor(tmp_path, repo, backend)
    first = processor.extract(
        lecture_id=lecture.lecture_id,
        canonical_pk=canonical.golden_pk,
        speaker_role="TA",
    )
    assert first.reused is False
    assert backend.calls == 2
    second = processor.extract(
        lecture_id=lecture.lecture_id,
        canonical_pk=canonical.golden_pk,
        speaker_role="TA",
    )
    assert second.reused is True
    assert second.run_pk == first.run_pk
    assert backend.calls == 2
    # Reuse-report statistics describe THIS invocation, not the source artifact build.
    assert second.cache_hit_count == 0
    assert second.provider_call_count == 0
    assert second.input_tokens == 0
    assert second.output_tokens == 0
    assert second.estimated_cost_usd == 0.0
    assert second.source_cache_hit_count == first.cache_hit_count
    assert second.source_provider_call_count == first.provider_call_count
    assert second.source_input_tokens == first.input_tokens
    assert second.source_output_tokens == first.output_tokens
    assert second.source_estimated_cost_usd == first.estimated_cost_usd




def test_stage82_completed_artifact_reuse_detects_tampering(tmp_path: Path):
    repo, lecture, canonical, _, block, _ = _fixture(tmp_path)
    backend = FakeBackend(block.block_pk)
    processor = _processor(tmp_path, repo, backend)
    first = processor.extract(
        lecture_id=lecture.lecture_id,
        canonical_pk=canonical.golden_pk,
        speaker_role="TA",
    )
    original = first.artifact_path.read_bytes()
    first.artifact_path.write_bytes(original + b" ")
    with pytest.raises(ClaimExtractionError, match="SHA-256 no longer matches"):
        processor.extract(
            lecture_id=lecture.lecture_id,
            canonical_pk=canonical.golden_pk,
            speaker_role="TA",
        )

def test_stage82_openai_backend_uses_content_addressed_cache_and_no_offsets_in_output_schema(tmp_path: Path):
    response_payload = {
        "claims": [{
            "claim_text": "The metric is RMSE.",
            "claim_category": "RESULT",
            "evidence_excerpt": "The metric is RMSE.",
            "source_language": "en",
            "concept_key": "RMSE",
            "resource_context": [],
        }]
    }

    class FakeResponses:
        def __init__(self):
            self.calls = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(
                output_text=json.dumps(response_payload),
                usage={"input_tokens": 120, "output_tokens": 40},
                id="resp_fixture",
            )

    fake_responses = FakeResponses()
    client = SimpleNamespace(responses=fake_responses)
    config = ClaimExtractionConfig(cache_enabled=True)
    backend = OpenAIAtomicClaimExtractor(
        config=config,
        cache_dir=tmp_path / "cache",
        client=client,
    )
    kwargs = dict(
        lecture_id="TSDA-2026F-20260910-L01",
        canonical_pk="golden_fixture",
        canonical_text_sha256="a" * 64,
        segment_id="C0001",
        segment_language="en",
        transcript_text="The metric is RMSE.",
        speaker_role="TA",
        speaker_label=None,
        pending_ambiguities=[],
        primary_resource_context=[],
    )
    first = backend.extract_segment(**kwargs)
    second = backend.extract_segment(**kwargs)
    assert first.cache_hit is False
    assert second.cache_hit is True
    assert len(fake_responses.calls) == 1
    instructions = fake_responses.calls[0]["instructions"]
    assert "evidence_excerpt in CANONICAL_TRANSCRIPT_SEGMENT" in instructions
    assert 'if the transcript says "we are", evidence_excerpt must not say "we\'re"' in instructions
    assert 'if it says "So you\'ll", do not return "You\'ll"' in instructions
    fmt = fake_responses.calls[0]["text"]["format"]
    claim_props = fmt["schema"]["properties"]["claims"]["items"]["properties"]
    assert "character-for-character contiguous substring" in claim_props["evidence_excerpt"]["description"]
    assert "start_char" not in claim_props
    assert "end_char" not in claim_props
    assert "timestamp" not in claim_props
    assert set(claim_props) == {
        "claim_text", "claim_category", "evidence_excerpt",
        "source_language", "concept_key", "resource_context",
    }
