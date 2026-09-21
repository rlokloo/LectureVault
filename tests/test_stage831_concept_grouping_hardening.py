from __future__ import annotations

from datetime import date
from pathlib import Path
import sqlite3

import pytest

from lecturevault.config import ConceptGroupingConfig, CourseConfig
from lecturevault.db.models import AtomicClaim
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.knowledge import grouping as grouping_module
from lecturevault.knowledge.grouping import (
    CONCEPT_GROUPER_VERSION,
    CONCEPT_GROUPING_CONTRACT_VERSION,
    ConceptGroupingError,
    OpenAIConceptGrouper,
    build_concept_seeds,
)


def _claim(*, pk: str, claim_id: str, category: str, text: str, concept_key: str) -> AtomicClaim:
    return AtomicClaim(
        claim_pk=pk,
        run_pk="claimrun_stage831",
        lecture_pk="lecture_stage831",
        claim_id=claim_id,
        claim_type="LECTURE_CLAIM",
        claim_category=category,
        claim_text=text,
        source_language="en",
        concept_key=concept_key,
        claim_status="EXTRACTED",
        speaker_role="TA",
        speaker_label="Lab TA",
        uncertainty_reason=None,
        created_at="2026-09-17T00:00:00+00:00",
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


def _repo_fixture(tmp_path: Path):
    db = tmp_path / "lv.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    repo.ensure_course(_course())
    lecture, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1, lecture_date=date(2026, 9, 10)
    )
    now = "2026-09-17T00:00:00+00:00"
    canonical_pk = "golden_stage831"
    claim_run_pk = "claimrun_stage831"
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
            (
                canonical_pk,
                lecture.lecture_pk,
                "a" * 64,
                "b" * 64,
                str(tmp_path / "canonical.json"),
                "c" * 64,
                "fixture",
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO claim_extraction_runs(
                run_pk, lecture_pk, canonical_pk, canonical_sha256,
                canonical_text_sha256, contract_version, extractor_version,
                input_hash, status, created_at, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'COMPLETED', ?, ?)
            """,
            (
                claim_run_pk,
                lecture.lecture_pk,
                canonical_pk,
                "c" * 64,
                "d" * 64,
                "stage82-claim-extraction-v1",
                "stage821-atomic-claim-extractor-v1",
                "e" * 64,
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO atomic_claims(
                claim_pk, run_pk, lecture_pk, claim_id, claim_type,
                claim_category, claim_text, source_language, concept_key,
                claim_status, speaker_role, speaker_label, uncertainty_reason, created_at
            ) VALUES (?, ?, ?, ?, 'LECTURE_CLAIM', 'ADMINISTRATIVE', ?, 'en', ?,
                      'EXTRACTED', 'TA', 'Lab TA', NULL, ?)
            """,
            (
                "claim_admin_mention",
                claim_run_pk,
                lecture.lecture_pk,
                "C0001-001",
                "The session will cover time-series decomposition today.",
                "time series decomposition",
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return repo, lecture, claim_run_pk


def test_stage831_mixed_admin_seed_can_be_academic_but_pure_admin_group_is_guarded(tmp_path: Path):
    mixed_claims = (
        _claim(
            pk="c1",
            claim_id="C0001-001",
            category="DEFINITION",
            text="Time-series decomposition breaks a series into components.",
            concept_key="Time Series Decomposition",
        ),
        _claim(
            pk="c2",
            claim_id="C0001-002",
            category="ADMINISTRATIVE",
            text="The session will cover time-series decomposition first.",
            concept_key="time-series decomposition",
        ),
        _claim(
            pk="c3",
            claim_id="C0001-003",
            category="ADMINISTRATIVE",
            text="The assignment is due on Thursday.",
            concept_key="Assignment Deadline",
        ),
    )
    seeds = build_concept_seeds(mixed_claims)
    by_key = {seed.normalized_key: seed for seed in seeds}
    mixed = by_key["time series decomposition"]
    deadline = by_key["assignment deadline"]
    assert mixed.all_administrative is False
    assert dict(mixed.category_counts) == {"ADMINISTRATIVE": 1, "DEFINITION": 1}
    assert deadline.all_administrative is True

    grouper = OpenAIConceptGrouper(
        config=ConceptGroupingConfig(max_groups=64), cache_dir=tmp_path / "cache", client=object()
    )
    parsed = grouper._validate_payload(
        {
            "groups": [
                {
                    "display_name": "Time Series Decomposition",
                    "concept_class": "ACADEMIC",
                    "seed_ids": [mixed.seed_id],
                },
                {
                    "display_name": "Assignment Deadlines",
                    "concept_class": "ADMINISTRATIVE",
                    "seed_ids": [deadline.seed_id],
                },
            ]
        },
        seeds=seeds,
        overlap_seed_pairs=(),
    )
    assert parsed[0].concept_class == "ACADEMIC"

    with pytest.raises(ConceptGroupingError, match="Purely administrative group"):
        grouper._validate_payload(
            {
                "groups": [
                    {
                        "display_name": "Time Series Decomposition",
                        "concept_class": "ACADEMIC",
                        "seed_ids": [mixed.seed_id],
                    },
                    {
                        "display_name": "Assignment Deadlines",
                        "concept_class": "ACADEMIC",
                        "seed_ids": [deadline.seed_id],
                    },
                ]
            },
            seeds=seeds,
            overlap_seed_pairs=(),
        )


def test_stage831_repository_allows_admin_claim_inside_semantic_academic_group(tmp_path: Path):
    assert SCHEMA_VERSION == 18
    repo, lecture, claim_run_pk = _repo_fixture(tmp_path)
    run, reused = repo.create_concept_grouping_run(
        lecture_pk=lecture.lecture_pk,
        claim_run_pk=claim_run_pk,
        claim_snapshot_sha256="1" * 64,
        contract_version=CONCEPT_GROUPING_CONTRACT_VERSION,
        grouper_version=CONCEPT_GROUPER_VERSION,
        prompt_version="stage831-concept-grouping-v2",
        input_hash="2" * 64,
    )
    assert reused is False
    group = repo.create_concept_group(
        grouping_run_pk=run.grouping_run_pk,
        concept_id="ACADEMIC_TIME_SERIES_DECOMPOSITION",
        display_name="Time Series Decomposition",
        normalized_name="time series decomposition",
        concept_class="ACADEMIC",
        sort_order=1,
    )
    membership = repo.add_concept_group_membership(
        grouping_run_pk=run.grouping_run_pk,
        concept_pk=group.concept_pk,
        claim_pk="claim_admin_mention",
        member_order=1,
    )
    assert membership.claim_pk == "claim_admin_mention"


def test_stage831_prompt_separates_claim_role_from_concept_class_and_guards_overmerge():
    prompt = grouping_module._PROMPT
    assert "claim_category describes the local rhetorical role" in prompt
    assert "does NOT make the whole concept ADMINISTRATIVE" in prompt
    assert "Linear Trend Model, Ordinary Least Squares, and Prediction/Confidence Intervals" in prompt
    assert "Trend, Seasonality, and Residuals" in prompt
    assert "YFinance" in prompt
    assert CONCEPT_GROUPING_CONTRACT_VERSION == "stage831-concept-grouping-v2"
    assert CONCEPT_GROUPER_VERSION == "stage831-concept-grouper-v2"
    assert ConceptGroupingConfig().prompt_version == "stage831-concept-grouping-v2"


def test_stage831_new_versions_create_new_grouping_identity_without_overwriting_old_run(tmp_path: Path):
    repo, lecture, claim_run_pk = _repo_fixture(tmp_path)
    old, old_reused = repo.create_concept_grouping_run(
        lecture_pk=lecture.lecture_pk,
        claim_run_pk=claim_run_pk,
        claim_snapshot_sha256="3" * 64,
        contract_version="stage83-concept-grouping-v1",
        grouper_version="stage83-concept-grouper-v1",
        prompt_version="stage83-concept-grouping-v1",
        input_hash="4" * 64,
    )
    new, new_reused = repo.create_concept_grouping_run(
        lecture_pk=lecture.lecture_pk,
        claim_run_pk=claim_run_pk,
        claim_snapshot_sha256="3" * 64,
        contract_version=CONCEPT_GROUPING_CONTRACT_VERSION,
        grouper_version=CONCEPT_GROUPER_VERSION,
        prompt_version="stage831-concept-grouping-v2",
        input_hash="5" * 64,
    )
    assert old_reused is False
    assert new_reused is False
    assert old.grouping_run_pk != new.grouping_run_pk
    assert repo.get_concept_grouping_run(old.grouping_run_pk) is not None
    assert repo.get_concept_grouping_run(new.grouping_run_pk) is not None
