from __future__ import annotations

from datetime import date
from pathlib import Path
import hashlib
import json
import sqlite3

import pytest

from lecturevault.config import ConceptGroupingConfig, CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.knowledge.grouping import (
    CONCEPT_GROUPING_CONTRACT_VERSION,
    CONCEPT_GROUPER_VERSION,
    ConceptGroupCandidate,
    ConceptGroupingBackendResult,
    ConceptGroupingError,
    ConceptGroupingProcessor,
    OpenAIConceptGrouper,
    build_concept_seeds,
    normalize_concept_key,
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
    )


def _fixture(tmp_path: Path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    course = repo.ensure_course(_course())
    lecture, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1, lecture_date=date(2026, 9, 10)
    )
    now = "2026-09-17T00:00:00+00:00"
    canonical_pk = "golden_stage83_fixture"
    claim_run_pk = "claimrun_stage83_fixture"
    rows = [
        ("claim_a1", "C0001-001", "DEFINITION", "Time-series decomposition breaks a series into components.", "Time Series Decomposition"),
        ("claim_a2", "C0002-001", "EXPLANATION", "Decomposition separates trend, seasonality, and residual structure.", "decomposition"),
        ("claim_l1", "C0001-002", "PROCEDURE", "Mount Google Drive before loading the dataset.", "Google Drive Setup"),
        ("claim_l2", "C0002-002", "PROCEDURE", "Use the Drive folder to access the shared dataset.", "google-drive setup"),
        ("claim_d1", "C0001-003", "ADMINISTRATIVE", "Students stay in their assigned groups.", "Team Groups"),
        ("claim_d2", "C0001-004", "EXPLANATION", "Working with assigned teammates is part of the team exercise.", "team partnership"),
        ("claim_o1", "C0002-003", "OTHER", "A brief unrelated comment was made.", "side comment"),
    ]
    conn = sqlite3.connect(db)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            """
            INSERT INTO golden_transcript_versions(
                golden_pk, lecture_pk, version_number, source_transcript_level,
                raw_snapshot_hash, resolution_snapshot_hash, artifact_path,
                sha256, producer_version, created_at
            ) VALUES (?, ?, 1, 'RAW', ?, ?, ?, ?, ?, ?)
            """,
            (canonical_pk, lecture.lecture_pk, "a"*64, "b"*64, str(tmp_path/"canonical.json"), "c"*64, "fixture", now),
        )
        conn.execute(
            """
            INSERT INTO claim_extraction_runs(
                run_pk, lecture_pk, canonical_pk, canonical_sha256,
                canonical_text_sha256, contract_version, extractor_version,
                input_hash, status, created_at, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'COMPLETED', ?, ?)
            """,
            (claim_run_pk, lecture.lecture_pk, canonical_pk, "c"*64, "d"*64,
             "stage82-claim-extraction-v1", "stage821-atomic-claim-extractor-v1", "e"*64, now, now),
        )
        for i, (claim_pk, claim_id, category, text, concept_key) in enumerate(rows):
            conn.execute(
                """
                INSERT INTO atomic_claims(
                    claim_pk, run_pk, lecture_pk, claim_id, claim_type,
                    claim_category, claim_text, source_language, concept_key,
                    claim_status, speaker_role, speaker_label, uncertainty_reason, created_at
                ) VALUES (?, ?, ?, ?, 'LECTURE_CLAIM', ?, ?, 'en', ?, 'EXTRACTED', 'TA', 'Lab TA', NULL, ?)
                """,
                (claim_pk, claim_run_pk, lecture.lecture_pk, claim_id, category, text, concept_key, now),
            )
            excerpt = f"evidence-{claim_id}"
            conn.execute(
                """
                INSERT INTO claim_evidence_spans(
                    evidence_pk, claim_pk, evidence_role, source_type,
                    canonical_pk, canonical_text_sha256, segment_id,
                    start_char, end_char, segment_start_char, segment_end_char,
                    excerpt, start_sec, end_sec, source_sha256, created_at
                ) VALUES (?, ?, 'CLAIM_SUPPORT', 'CANONICAL_TRANSCRIPT', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"ev_{claim_pk}", claim_pk, canonical_pk, "d"*64,
                    claim_id.split("-")[0], i*20, i*20+len(excerpt), 0, len(excerpt),
                    excerpt, float(i*10), float(i*10+20), "d"*64, now,
                ),
            )
        conn.execute(
            """
            INSERT INTO claim_relations(
                relation_pk, run_pk, source_claim_pk, target_claim_pk, relation_type, created_at
            ) VALUES ('rel1', ?, 'claim_a2', 'claim_a1', 'OVERLAP_DUPLICATE_OF', ?)
            """,
            (claim_run_pk, now),
        )
        conn.commit()
    finally:
        conn.close()
    return db, repo, lecture, claim_run_pk


class FakeConceptBackend:
    def __init__(self):
        self.calls = 0

    def group(self, **kwargs):
        self.calls += 1
        seeds = kwargs["seeds"]
        ids = {seed.normalized_key: seed.seed_id for seed in seeds}
        groups = (
            ConceptGroupCandidate(
                "Time Series Decomposition", "ACADEMIC",
                (ids["time series decomposition"], ids["decomposition"]),
            ),
            ConceptGroupCandidate(
                "Google Drive Setup", "LAB_PROCEDURE", (ids["google drive setup"],),
            ),
            ConceptGroupCandidate(
                "Team Collaboration", "ADMINISTRATIVE",
                (ids["team groups"], ids["team partnership"]),
            ),
            ConceptGroupCandidate("Side Comment", "OTHER", (ids["side comment"],)),
        )
        return ConceptGroupingBackendResult(
            groups=groups,
            model="fake-model",
            prompt_version="fake-prompt",
            cache_key="cache-key",
            cache_path=Path("fake-cache.json"),
            cache_hit=False,
            request_id="req-1",
            input_tokens=500,
            output_tokens=120,
            estimated_cost_usd=0.00244,
        )


def _processor(tmp_path: Path, repo, backend):
    config = ConceptGroupingConfig(model="gpt-5.6-terra", max_groups=64)
    return ConceptGroupingProcessor(
        repository=repo,
        config=config,
        backend=backend,
        output_root=tmp_path / "concepts",
    )


def test_stage83_schema_v10_additive_and_v9_upgrade_preserves_claims(tmp_path: Path):
    assert SCHEMA_VERSION == 11
    db, _, _, claim_run_pk = _fixture(tmp_path)
    conn = sqlite3.connect(db)
    try:
        for table in ("concept_group_memberships", "concept_groups", "concept_grouping_runs"):
            conn.execute(f"DROP TABLE {table}")
        conn.execute("UPDATE schema_meta SET value='9' WHERE key='schema_version'")
        before = conn.execute("SELECT COUNT(*) FROM atomic_claims WHERE run_pk=?", (claim_run_pk,)).fetchone()[0]
        conn.commit()
    finally:
        conn.close()
    initialize_database(db)
    conn = sqlite3.connect(db)
    try:
        version = conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0]
        after = conn.execute("SELECT COUNT(*) FROM atomic_claims WHERE run_pk=?", (claim_run_pk,)).fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert version == "11"
    assert before == after == 7
    assert {"concept_grouping_runs", "concept_groups", "concept_group_memberships"}.issubset(tables)


def test_stage83_normalization_and_processor_partition_without_mutating_claims(tmp_path: Path):
    _, repo, lecture, claim_run_pk = _fixture(tmp_path)
    claims_before = repo.list_atomic_claims(claim_run_pk)
    assert normalize_concept_key(" Google-Drive   Setup ") == "google drive setup"
    seeds = build_concept_seeds(claims_before)
    drive_seed = [s for s in seeds if s.normalized_key == "google drive setup"][0]
    assert set(drive_seed.claim_ids) == {"C0001-002", "C0002-002"}

    backend = FakeConceptBackend()
    report = _processor(tmp_path, repo, backend).group(
        lecture_id=lecture.lecture_id,
        claim_run_pk=claim_run_pk,
    )
    assert report.contract_version == CONCEPT_GROUPING_CONTRACT_VERSION
    assert report.grouper_version == CONCEPT_GROUPER_VERSION
    assert report.group_count == 4
    assert report.membership_count == 7
    assert (report.academic_count, report.lab_procedure_count, report.administrative_count, report.other_count) == (1, 1, 1, 1)
    assert report.provider_call_count == 1
    assert backend.calls == 1

    groups = repo.list_concept_groups(report.grouping_run_pk)
    memberships = repo.list_concept_group_memberships(report.grouping_run_pk)
    assert len(groups) == 4
    assert len(memberships) == 7
    by_name = {g.display_name: g for g in groups}
    assert by_name["Time Series Decomposition"].concept_class == "ACADEMIC"
    assert by_name["Google Drive Setup"].concept_class == "LAB_PROCEDURE"
    assert by_name["Team Collaboration"].concept_class == "ADMINISTRATIVE"
    claims_after = repo.list_atomic_claims(claim_run_pk)
    assert claims_after == claims_before


def test_stage83_validator_blocks_missing_pure_admin_and_overlap_split(tmp_path: Path):
    _, repo, _, claim_run_pk = _fixture(tmp_path)
    claims = repo.list_atomic_claims(claim_run_pk)
    seeds = build_concept_seeds(claims)
    seed_by_key = {s.normalized_key: s for s in seeds}
    grouper = OpenAIConceptGrouper(
        config=ConceptGroupingConfig(max_groups=64), cache_dir=tmp_path / "cache", client=object()
    )
    all_ids = [s.seed_id for s in seeds]
    with pytest.raises(ConceptGroupingError, match="omitted seeds"):
        grouper._validate_payload(
            {"groups": [{"display_name": "Only One", "concept_class": "ACADEMIC", "seed_ids": [all_ids[0]]}]},
            seeds=seeds,
            overlap_seed_pairs=(),
        )
    admin = seed_by_key["team groups"].seed_id
    other_ids = [s.seed_id for s in seeds if s.seed_id != admin]
    with pytest.raises(ConceptGroupingError, match="must be ADMINISTRATIVE"):
        grouper._validate_payload(
            {"groups": [
                {"display_name": "Bad", "concept_class": "ACADEMIC", "seed_ids": [admin]},
                {"display_name": "Rest", "concept_class": "OTHER", "seed_ids": other_ids},
            ]},
            seeds=seeds,
            overlap_seed_pairs=(),
        )
    a = seed_by_key["time series decomposition"].seed_id
    b = seed_by_key["decomposition"].seed_id
    rest = [s.seed_id for s in seeds if s.seed_id not in {a, b}]
    # Put the pure-admin seed in ADMIN to get past the class guard, but split overlap pair a/b.
    payload_groups = [
        {"display_name": "A", "concept_class": "ACADEMIC", "seed_ids": [a]},
        {"display_name": "B", "concept_class": "ACADEMIC", "seed_ids": [b]},
        {"display_name": "Admin", "concept_class": "ADMINISTRATIVE", "seed_ids": [admin]},
    ]
    remaining_non_admin = [sid for sid in rest if sid != admin]
    if remaining_non_admin:
        payload_groups.append({"display_name": "Rest", "concept_class": "OTHER", "seed_ids": remaining_non_admin})
    with pytest.raises(ConceptGroupingError, match="Overlap-duplicate seeds"):
        grouper._validate_payload(
            {"groups": payload_groups}, seeds=seeds, overlap_seed_pairs=((a, b),)
        )


def test_stage83_exact_completed_run_reuses_artifact_without_provider_call(tmp_path: Path):
    _, repo, lecture, claim_run_pk = _fixture(tmp_path)
    backend = FakeConceptBackend()
    processor = _processor(tmp_path, repo, backend)
    first = processor.group(lecture_id=lecture.lecture_id, claim_run_pk=claim_run_pk)
    second = processor.group(lecture_id=lecture.lecture_id, claim_run_pk=claim_run_pk)
    assert first.reused is False
    assert second.reused is True
    assert second.grouping_run_pk == first.grouping_run_pk
    assert backend.calls == 1
    assert second.provider_call_count == 0
    assert second.input_tokens == 0
    assert second.output_tokens == 0
    assert second.estimated_cost_usd == 0.0
    assert second.source_provider_call_count == 1
    assert second.source_input_tokens == 500
    assert second.source_output_tokens == 120


def test_stage83_completed_artifact_reuse_detects_tampering(tmp_path: Path):
    _, repo, lecture, claim_run_pk = _fixture(tmp_path)
    backend = FakeConceptBackend()
    processor = _processor(tmp_path, repo, backend)
    first = processor.group(lecture_id=lecture.lecture_id, claim_run_pk=claim_run_pk)
    first.artifact_path.write_text('{"tampered":true}\n', encoding="utf-8")
    with pytest.raises(ConceptGroupingError, match="SHA-256 mismatch"):
        processor.group(lecture_id=lecture.lecture_id, claim_run_pk=claim_run_pk)
