from __future__ import annotations

from datetime import date
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.knowledge.claims import (
    CLAIM_CATEGORIES,
    CLAIM_STATUSES,
    CLAIM_TYPE_LECTURE,
    EVIDENCE_ROLES,
    EVIDENCE_SOURCE_TYPES,
)


CONTRACT = "stage80-contract-v1"
EXTRACTOR = "stage80-foundation-v1"
INPUT_HASH = "i" * 64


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


def _setup(tmp_path: Path):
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
    canonical_dir = tmp_path / "canonical_v0001"
    canonical_dir.mkdir()
    segment_one = "A time series is indexed in time order. Fit the model on the training set."
    segment_two = "Autocorrelation is discussed here."
    canonical_text = segment_one + "\n" + segment_two
    text_bytes = canonical_text.encode("utf-8")
    text_sha = hashlib.sha256(text_bytes).hexdigest()
    text_path = canonical_dir / "canonical_transcript.txt"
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
        "segment_count": 2,
        "segments": [
            {
                "segment_pk": "segment_fixture_1", "segment_id": "C0001",
                "start_sec": 0.0, "end_sec": 30.0, "language": "en",
                "canonical_text": segment_one,
                "pending_ambiguity_pks": [], "raw_preserving_ambiguity_pks": [],
            },
            {
                "segment_pk": "segment_fixture_2", "segment_id": "C0002",
                "start_sec": 20.0, "end_sec": 50.0, "language": "en",
                "canonical_text": segment_two,
                "pending_ambiguity_pks": [], "raw_preserving_ambiguity_pks": [],
            },
        ],
        "text_artifact_file": "canonical_transcript.txt",
        "text_sha256": text_sha,
        "text": canonical_text,
    }
    artifact_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    artifact_sha = hashlib.sha256(artifact_bytes).hexdigest()
    canonical_path = canonical_dir / "canonical_transcript.json"
    canonical_path.write_bytes(artifact_bytes)
    canonical = repo.create_golden_transcript_version(
        lecture_pk=lecture.lecture_pk,
        raw_snapshot_hash="a" * 64,
        resolution_snapshot_hash="b" * 64,
        artifact_path=canonical_path,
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
        input_hash=INPUT_HASH,
    )
    assert reused is False
    return db, repo, course, lecture, canonical, run


def _resource(repo, course, lecture, tmp_path: Path, *, bind: bool = True):
    sha = "d" * 64
    resource = repo.ensure_resource(
        course_pk=course.course_pk,
        resource_type="LECTURE_SLIDE",
        file_path_or_url=str(tmp_path / "slides.pptx"),
        file_name="slides.pptx",
        mime_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        sha256=sha,
        parse_status="PARSED",
    )
    version = repo.create_resource_version(
        resource_pk=resource.resource_pk,
        sha256=sha,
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
            "text": "Autocorrelation is discussed here.",
            "metadata": {},
        }],
    )[0]
    if bind:
        repo.upsert_lecture_resource_binding(
            lecture_pk=lecture.lecture_pk,
            resource_pk=resource.resource_pk,
            version_pk=version.version_pk,
            role="PRIMARY",
            selected_by="USER",
        )
    return resource, version, block


def test_stage80_schema_v9_is_additive_and_fixed_enums_exist(tmp_path: Path):
    assert SCHEMA_VERSION == 15
    assert CLAIM_TYPE_LECTURE == "LECTURE_CLAIM"
    assert CLAIM_CATEGORIES == {
        "DEFINITION", "EXPLANATION", "EXAMPLE", "PROCEDURE",
        "RESULT", "ADMINISTRATIVE", "OTHER",
    }
    assert CLAIM_STATUSES == {"EXTRACTED", "UNCERTAIN", "BLOCKED"}
    assert EVIDENCE_SOURCE_TYPES == {"CANONICAL_TRANSCRIPT", "PRIMARY_RESOURCE", "COURSE_CONTEXT"}
    assert EVIDENCE_ROLES == {"CLAIM_SUPPORT", "RESOURCE_CONTEXT", "CONFLICT_CONTEXT"}

    db, *_ = _setup(tmp_path)
    conn = sqlite3.connect(db)
    try:
        version = conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert version == "15"
    assert {"claims", "claim_evidence"}.issubset(tables)  # legacy preserved
    assert {
        "claim_extraction_runs", "atomic_claims", "claim_evidence_spans",
        "claim_ambiguity_dependencies", "claim_relations",
    }.issubset(tables)


def test_stage80_run_pins_canonical_and_reuses_exact_identity(tmp_path: Path):
    _, repo, _, lecture, canonical, run = _setup(tmp_path)
    same, reused = repo.create_claim_extraction_run(
        lecture_pk=lecture.lecture_pk,
        canonical_pk=canonical.golden_pk,
        canonical_sha256=run.canonical_sha256,
        canonical_text_sha256=run.canonical_text_sha256,
        contract_version=CONTRACT,
        extractor_version=EXTRACTOR,
        input_hash=INPUT_HASH,
    )
    assert reused is True
    assert same.run_pk == run.run_pk

    with pytest.raises(ValueError, match="artifact SHA-256 mismatch"):
        repo.create_claim_extraction_run(
            lecture_pk=lecture.lecture_pk,
            canonical_pk=canonical.golden_pk,
            canonical_sha256="0" * 64,
            canonical_text_sha256=run.canonical_text_sha256,
            contract_version=CONTRACT,
            extractor_version=EXTRACTOR,
            input_hash="j" * 64,
        )


def test_stage80_atomic_claim_enforces_type_category_status_and_uncertainty_reason(tmp_path: Path):
    _, repo, _, _, _, run = _setup(tmp_path)
    claim = repo.create_atomic_claim(
        run_pk=run.run_pk,
        claim_id="C0001",
        claim_category="DEFINITION",
        claim_text="A time series is indexed in time order.",
        claim_status="EXTRACTED",
        source_language="en",
        speaker_role="TA",
    )
    assert claim.claim_type == "LECTURE_CLAIM"
    assert claim.speaker_role == "TA"

    with pytest.raises(ValueError, match="claim_type=LECTURE_CLAIM"):
        repo.create_atomic_claim(
            run_pk=run.run_pk, claim_id="R1", claim_type="RESOURCE_CONTEXT",
            claim_category="OTHER", claim_text="Only on the slide.", claim_status="EXTRACTED",
        )
    with pytest.raises(ValueError, match="Unsupported claim category"):
        repo.create_atomic_claim(
            run_pk=run.run_pk, claim_id="C2", claim_category="FACT",
            claim_text="x", claim_status="EXTRACTED",
        )
    with pytest.raises(ValueError, match="require uncertainty_reason"):
        repo.create_atomic_claim(
            run_pk=run.run_pk, claim_id="C3", claim_category="OTHER",
            claim_text="unclear", claim_status="BLOCKED",
        )


def test_stage80_transcript_evidence_is_primary_support_and_pins_canonical_text_hash(tmp_path: Path):
    _, repo, _, _, canonical, run = _setup(tmp_path)
    claim = repo.create_atomic_claim(
        run_pk=run.run_pk, claim_id="C1", claim_category="PROCEDURE",
        claim_text="Fit the model on the training set.", claim_status="EXTRACTED",
    )
    excerpt = "Fit the model on the training set."
    canonical_text = json.loads(Path(canonical.artifact_path).read_text(encoding="utf-8"))["text"]
    start = canonical_text.index(excerpt)
    end = start + len(excerpt)
    evidence = repo.add_claim_evidence_span(
        claim_pk=claim.claim_pk,
        evidence_role="CLAIM_SUPPORT",
        source_type="CANONICAL_TRANSCRIPT",
        canonical_pk=canonical.golden_pk,
        canonical_text_sha256=run.canonical_text_sha256,
        segment_id="C0001",
        start_char=start,
        end_char=end,
        excerpt=excerpt,
        start_sec=0.0,
        end_sec=30.0,
        source_sha256=run.canonical_text_sha256,
    )
    assert evidence.start_char == start
    assert evidence.end_char == end
    assert evidence.segment_start_char == start
    assert evidence.segment_end_char == end

    with pytest.raises(ValueError, match="Canonical text SHA-256 mismatch"):
        repo.add_claim_evidence_span(
            claim_pk=claim.claim_pk,
            evidence_role="CLAIM_SUPPORT",
            source_type="CANONICAL_TRANSCRIPT",
            canonical_pk=canonical.golden_pk,
            canonical_text_sha256="0" * 64,
            start_char=0,
            end_char=2,
            excerpt="xx",
            source_sha256="0" * 64,
        )


def test_stage80_primary_resource_is_context_only_and_requires_exact_bound_version(tmp_path: Path):
    _, repo, course, lecture, _, run = _setup(tmp_path)
    claim = repo.create_atomic_claim(
        run_pk=run.run_pk, claim_id="C1", claim_category="EXPLANATION",
        claim_text="The TA explains autocorrelation.", claim_status="EXTRACTED",
    )
    resource, version, block = _resource(repo, course, lecture, tmp_path, bind=True)
    evidence = repo.add_claim_evidence_span(
        claim_pk=claim.claim_pk,
        evidence_role="RESOURCE_CONTEXT",
        source_type="PRIMARY_RESOURCE",
        excerpt=block.text,
        source_sha256=version.sha256,
        resource_pk=resource.resource_pk,
        version_pk=version.version_pk,
        block_pk=block.block_pk,
        locator_json=block.locator_json,
    )
    assert evidence.evidence_role == "RESOURCE_CONTEXT"

    with pytest.raises(ValueError, match="cannot be the primary CLAIM_SUPPORT"):
        repo.add_claim_evidence_span(
            claim_pk=claim.claim_pk,
            evidence_role="CLAIM_SUPPORT",
            source_type="PRIMARY_RESOURCE",
            excerpt=block.text,
            source_sha256=version.sha256,
            resource_pk=resource.resource_pk,
            version_pk=version.version_pk,
            block_pk=block.block_pk,
        )

    # A same-course resource version that is not the lecture's pinned PRIMARY is not PRIMARY evidence.
    r2, v2, b2 = _resource(repo, course, lecture, tmp_path / "other", bind=False)
    with pytest.raises(ValueError, match="exact bound PRIMARY version"):
        repo.add_claim_evidence_span(
            claim_pk=claim.claim_pk,
            evidence_role="RESOURCE_CONTEXT",
            source_type="PRIMARY_RESOURCE",
            excerpt=b2.text,
            source_sha256=v2.sha256,
            resource_pk=r2.resource_pk,
            version_pk=v2.version_pk,
            block_pk=b2.block_pk,
        )


def test_stage80_critical_unresolved_dependency_blocks_extracted_status(tmp_path: Path):
    _, repo, _, lecture, _, run = _setup(tmp_path)
    segment = repo.replace_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
        segments=[{
            "segment_id": "C0001", "start_sec": 0.0, "end_sec": 30.0,
            "text": "We use an unclear technical term here.", "language": "en",
        }],
    )[0]
    ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture.lecture_pk,
        segment_pk=segment.segment_pk,
        raw_start_char=10,
        raw_end_char=17,
        raw_text="unclear",
        ambiguity_type="TECHNICAL_TERM",
        detection_method="FIXTURE",
        detector_version="stage80-test",
        detection_score=0.9,
    )
    extracted = repo.create_atomic_claim(
        run_pk=run.run_pk, claim_id="C1", claim_category="OTHER",
        claim_text="A proposition that depends on the unclear span.", claim_status="EXTRACTED",
    )
    with pytest.raises(ValueError, match="critically on an unresolved ambiguity"):
        repo.add_claim_ambiguity_dependency(
            claim_pk=extracted.claim_pk,
            ambiguity_pk=ambiguity.ambiguity_pk,
            dependency_type="MEANING_CRITICAL",
        )

    blocked = repo.create_atomic_claim(
        run_pk=run.run_pk, claim_id="C2", claim_category="OTHER",
        claim_text="A blocked proposition.", claim_status="BLOCKED",
        uncertainty_reason="Meaning depends on unresolved transcript ambiguity.",
    )
    dependency = repo.add_claim_ambiguity_dependency(
        claim_pk=blocked.claim_pk,
        ambiguity_pk=ambiguity.ambiguity_pk,
        dependency_type="MEANING_CRITICAL",
    )
    assert dependency.ambiguity_status_snapshot == "DETECTED"


def test_stage80_overlap_duplicate_relation_stays_within_run(tmp_path: Path):
    _, repo, _, lecture, canonical, run = _setup(tmp_path)
    one = repo.create_atomic_claim(
        run_pk=run.run_pk, claim_id="C1", claim_category="EXAMPLE",
        claim_text="Repeated overlap sentence.", claim_status="EXTRACTED",
    )
    two = repo.create_atomic_claim(
        run_pk=run.run_pk, claim_id="C2", claim_category="EXAMPLE",
        claim_text="Repeated overlap sentence.", claim_status="EXTRACTED",
    )
    relation = repo.add_claim_relation(
        run_pk=run.run_pk,
        source_claim_pk=two.claim_pk,
        target_claim_pk=one.claim_pk,
    )
    assert relation.relation_type == "OVERLAP_DUPLICATE_OF"

    with pytest.raises(ValueError, match="cannot be an overlap duplicate of itself"):
        repo.add_claim_relation(
            run_pk=run.run_pk,
            source_claim_pk=one.claim_pk,
            target_claim_pk=one.claim_pk,
        )

    other_run, _ = repo.create_claim_extraction_run(
        lecture_pk=lecture.lecture_pk,
        canonical_pk=canonical.golden_pk,
        canonical_sha256=run.canonical_sha256,
        canonical_text_sha256=run.canonical_text_sha256,
        contract_version=CONTRACT,
        extractor_version="stage80-foundation-v2",
        input_hash="z" * 64,
    )
    three = repo.create_atomic_claim(
        run_pk=other_run.run_pk, claim_id="C3", claim_category="EXAMPLE",
        claim_text="Repeated overlap sentence.", claim_status="EXTRACTED",
    )
    with pytest.raises(ValueError, match="within one extraction run"):
        repo.add_claim_relation(
            run_pk=run.run_pk,
            source_claim_pk=one.claim_pk,
            target_claim_pk=three.claim_pk,
        )


def test_stage80_reinitialize_additively_upgrades_v8_shape_and_preserves_legacy_claim_rows(tmp_path: Path):
    db = tmp_path / "upgrade.sqlite3"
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
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            """
            INSERT INTO claims(
                claim_pk, lecture_pk, claim_id, claim_type, topic,
                claim_text_en, risk_level, verification_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy_claim_1", lecture.lecture_pk, "legacy-1", "LEGACY",
                "topic", "legacy text", None, None, "2026-09-16T00:00:00+00:00",
            ),
        )
        conn.execute("DROP TABLE claim_relations")
        conn.execute("DROP TABLE claim_ambiguity_dependencies")
        conn.execute("DROP TABLE claim_evidence_spans")
        conn.execute("DROP TABLE atomic_claims")
        conn.execute("DROP TABLE claim_extraction_runs")
        conn.execute("UPDATE schema_meta SET value='8' WHERE key='schema_version'")
        conn.commit()
    finally:
        conn.close()

    initialize_database(db)
    conn = sqlite3.connect(db)
    try:
        version = conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]
        legacy = conn.execute(
            "SELECT claim_id, claim_text_en FROM claims WHERE claim_pk='legacy_claim_1'"
        ).fetchone()
        stage8_tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'claim_%' OR name='atomic_claims'"
            ).fetchall()
        }
    finally:
        conn.close()
    assert version == "15"
    assert legacy == ("legacy-1", "legacy text")
    assert "claim_extraction_runs" in stage8_tables
    assert "atomic_claims" in stage8_tables
