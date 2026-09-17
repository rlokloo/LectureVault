from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path

import pytest

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.knowledge.evidence import (
    EVIDENCE_LOCATOR_VERSION,
    CanonicalEvidenceIntegrityError,
    CanonicalEvidenceLocationError,
    CanonicalEvidenceLocator,
)


CONTRACT = "stage80-contract-v1"
EXTRACTOR = "stage81-evidence-locator-v1"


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


def _write_canonical(tmp_path: Path, *, lecture) -> tuple[Path, str, str, str]:
    root = tmp_path / "canonical_v0001"
    root.mkdir()
    texts = (
        "Fit the model. Evaluate it.",
        "Repeated phrase. Repeated phrase.",
        "평균은 일정합니다.",
    )
    whole_text = "\n".join(texts)
    text_bytes = whole_text.encode("utf-8")
    text_sha = hashlib.sha256(text_bytes).hexdigest()
    text_path = root / "canonical_transcript.txt"
    text_path.write_bytes(text_bytes)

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
        "segment_count": 3,
        "segments": [
            {
                "segment_pk": "seg_fixture_1",
                "segment_id": "C0001",
                "start_sec": 0.0,
                "end_sec": 30.0,
                "language": "en",
                "canonical_text": texts[0],
                "pending_ambiguity_pks": [],
                "raw_preserving_ambiguity_pks": [],
            },
            {
                "segment_pk": "seg_fixture_2",
                "segment_id": "C0002",
                "start_sec": 20.0,
                "end_sec": 50.0,
                "language": "en",
                "canonical_text": texts[1],
                "pending_ambiguity_pks": ["ambiguity_pending_fixture"],
                "raw_preserving_ambiguity_pks": ["ambiguity_pending_fixture"],
            },
            {
                "segment_pk": "seg_fixture_3",
                "segment_id": "C0003",
                "start_sec": 40.0,
                "end_sec": 70.0,
                "language": "ko",
                "canonical_text": texts[2],
                "pending_ambiguity_pks": [],
                "raw_preserving_ambiguity_pks": [],
            },
        ],
        "text_artifact_file": "canonical_transcript.txt",
        "text_sha256": text_sha,
        "text": whole_text,
    }
    artifact_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    artifact_sha = hashlib.sha256(artifact_bytes).hexdigest()
    artifact_path = root / "canonical_transcript.json"
    artifact_path.write_bytes(artifact_bytes)
    return artifact_path, artifact_sha, text_sha, whole_text


def _setup(tmp_path: Path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    cfg = _course()
    repo.ensure_course(cfg)
    lecture, _ = repo.create_lecture(
        course_code=cfg.code,
        term=cfg.term,
        lecture_sequence=1,
        lecture_date=date(2026, 9, 10),
    )
    artifact_path, artifact_sha, text_sha, whole_text = _write_canonical(
        tmp_path, lecture=lecture
    )
    canonical = repo.create_golden_transcript_version(
        lecture_pk=lecture.lecture_pk,
        raw_snapshot_hash="a" * 64,
        resolution_snapshot_hash="b" * 64,
        artifact_path=artifact_path,
        sha256=artifact_sha,
        producer_version="stage751-canonical-v1",
    )
    run, reused = repo.create_claim_extraction_run(
        lecture_pk=lecture.lecture_pk,
        canonical_pk=canonical.golden_pk,
        canonical_sha256=artifact_sha,
        canonical_text_sha256=text_sha,
        contract_version=CONTRACT,
        extractor_version=EXTRACTOR,
        input_hash="i" * 64,
    )
    assert reused is False
    return repo, lecture, canonical, run, whole_text


def test_stage81_locator_loads_pinned_canonical_and_exact_segment_offsets(tmp_path: Path):
    assert SCHEMA_VERSION == 10
    repo, _, canonical, run, whole_text = _setup(tmp_path)
    locator = CanonicalEvidenceLocator.from_extraction_run(repository=repo, run_pk=run.run_pk)

    location = locator.find_exact(excerpt="Evaluate it.", segment_id="C0001")
    expected_start = whole_text.index("Evaluate it.")
    assert location.canonical_pk == canonical.golden_pk
    assert location.canonical_text_sha256 == run.canonical_text_sha256
    assert location.start_char == expected_start
    assert location.end_char == expected_start + len("Evaluate it.")
    assert location.segment_start_char == len("Fit the model. ")
    assert location.segment_end_char == len("Fit the model. Evaluate it.")
    assert location.start_sec == 0.0
    assert location.end_sec == 30.0
    assert location.locator_version == EVIDENCE_LOCATOR_VERSION
    payload = json.loads(location.locator_json())
    assert payload["span_semantics"] == "HALF_OPEN"
    assert payload["timestamp_semantics"] == "SOURCE_CHUNK_ENVELOPE"


def test_stage81_repository_revalidates_exact_excerpt_and_autofills_segment_locator(tmp_path: Path):
    repo, _, canonical, run, whole_text = _setup(tmp_path)
    claim = repo.create_atomic_claim(
        run_pk=run.run_pk,
        claim_id="C0001",
        claim_category="PROCEDURE",
        claim_text="The model is evaluated.",
        claim_status="EXTRACTED",
        source_language="en",
        speaker_role="TA",
    )
    excerpt = "Evaluate it."
    start = whole_text.index(excerpt)
    evidence = repo.add_claim_evidence_span(
        claim_pk=claim.claim_pk,
        evidence_role="CLAIM_SUPPORT",
        source_type="CANONICAL_TRANSCRIPT",
        canonical_pk=canonical.golden_pk,
        canonical_text_sha256=run.canonical_text_sha256,
        start_char=start,
        end_char=start + len(excerpt),
        excerpt=excerpt,
        source_sha256=run.canonical_text_sha256,
    )
    assert evidence.segment_id == "C0001"
    assert evidence.segment_start_char == len("Fit the model. ")
    assert evidence.segment_end_char == len("Fit the model. Evaluate it.")
    assert evidence.start_sec == 0.0
    assert evidence.end_sec == 30.0
    locator_payload = json.loads(evidence.locator_json)
    assert locator_payload["locator_version"] == EVIDENCE_LOCATOR_VERSION

    with pytest.raises(CanonicalEvidenceLocationError, match="does not exactly equal"):
        repo.add_claim_evidence_span(
            claim_pk=claim.claim_pk,
            evidence_role="CLAIM_SUPPORT",
            source_type="CANONICAL_TRANSCRIPT",
            canonical_pk=canonical.golden_pk,
            canonical_text_sha256=run.canonical_text_sha256,
            start_char=start,
            end_char=start + len(excerpt),
            excerpt="Evaluate that.",
            source_sha256=run.canonical_text_sha256,
        )


def test_stage81_rejects_wrong_segment_coordinates_and_chunk_envelope(tmp_path: Path):
    repo, _, canonical, run, whole_text = _setup(tmp_path)
    claim = repo.create_atomic_claim(
        run_pk=run.run_pk,
        claim_id="C0001",
        claim_category="PROCEDURE",
        claim_text="The model is evaluated.",
        claim_status="EXTRACTED",
    )
    excerpt = "Evaluate it."
    start = whole_text.index(excerpt)
    common = dict(
        claim_pk=claim.claim_pk,
        evidence_role="CLAIM_SUPPORT",
        source_type="CANONICAL_TRANSCRIPT",
        canonical_pk=canonical.golden_pk,
        canonical_text_sha256=run.canonical_text_sha256,
        start_char=start,
        end_char=start + len(excerpt),
        excerpt=excerpt,
        source_sha256=run.canonical_text_sha256,
    )
    with pytest.raises(CanonicalEvidenceLocationError, match="segment mismatch"):
        repo.add_claim_evidence_span(**common, segment_id="C0002")
    with pytest.raises(ValueError, match="segment_start_char"):
        repo.add_claim_evidence_span(**common, segment_start_char=0)
    with pytest.raises(ValueError, match="source chunk evidence envelope"):
        repo.add_claim_evidence_span(**common, start_sec=1.0)


def test_stage81_duplicate_excerpt_requires_explicit_occurrence(tmp_path: Path):
    repo, _, _, run, _ = _setup(tmp_path)
    locator = CanonicalEvidenceLocator.from_extraction_run(repository=repo, run_pk=run.run_pk)

    with pytest.raises(CanonicalEvidenceLocationError, match="ambiguous: 2 matches"):
        locator.find_exact(excerpt="Repeated phrase.", segment_id="C0002")
    second = locator.find_exact(
        excerpt="Repeated phrase.",
        segment_id="C0002",
        occurrence=2,
    )
    segment = locator.document.segment("C0002")
    assert second.segment_start_char == segment.text.rindex("Repeated phrase.")


def test_stage81_cross_segment_or_newline_span_is_rejected(tmp_path: Path):
    repo, _, _, run, whole_text = _setup(tmp_path)
    locator = CanonicalEvidenceLocator.from_extraction_run(repository=repo, run_pk=run.run_pk)
    newline = whole_text.index("\n")
    with pytest.raises(CanonicalEvidenceLocationError, match="within exactly one segment"):
        locator.locate_span(start_char=newline - 2, end_char=newline + 3)


def test_stage81_run_creation_rejects_unverified_canonical_text_hash(tmp_path: Path):
    repo, lecture, canonical, run, _ = _setup(tmp_path)
    assert repo.get_claim_extraction_run(run.run_pk) == run
    assert repo.get_golden_transcript_version(canonical.golden_pk) == canonical

    with pytest.raises(CanonicalEvidenceIntegrityError, match="extraction-run provenance"):
        repo.create_claim_extraction_run(
            lecture_pk=lecture.lecture_pk,
            canonical_pk=canonical.golden_pk,
            canonical_sha256=canonical.sha256,
            canonical_text_sha256="0" * 64,
            contract_version=CONTRACT,
            extractor_version="stage81-bad-text-hash",
            input_hash="z" * 64,
        )


def test_stage81_detects_frozen_canonical_json_or_text_tampering(tmp_path: Path):
    repo, _, canonical, run, _ = _setup(tmp_path)
    artifact_path = Path(canonical.artifact_path)
    original_artifact = artifact_path.read_bytes()
    artifact_path.write_bytes(original_artifact + b" ")
    with pytest.raises(CanonicalEvidenceIntegrityError, match="artifact SHA-256 mismatch"):
        CanonicalEvidenceLocator.from_extraction_run(repository=repo, run_pk=run.run_pk)

    artifact_path.write_bytes(original_artifact)
    payload = json.loads(artifact_path.read_text(encoding="utf-8"))
    text_path = artifact_path.parent / payload["text_artifact_file"]
    text_path.write_text(payload["text"] + "tampered", encoding="utf-8")
    with pytest.raises(CanonicalEvidenceIntegrityError, match="text artifact SHA-256 mismatch"):
        CanonicalEvidenceLocator.from_extraction_run(repository=repo, run_pk=run.run_pk)
