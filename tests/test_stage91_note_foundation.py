from __future__ import annotations

from dataclasses import asdict
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3

import pytest

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.knowledge.evidence import load_canonical_evidence_document
from lecturevault.knowledge.grouping import build_claim_snapshot
from lecturevault.notes.foundation import (
    NOTE_ARTIFACT_SCHEMA,
    NOTE_CONTRACT_VERSION,
    NOTE_GENERATOR_VERSION,
    NoteDraftMaterializer,
    NoteFoundationError,
    build_note_source_snapshot,
    section_audio_evidence_ranges,
)


def _course() -> CourseConfig:
    return CourseConfig(
        code="TSDA",
        slug="time_series_data_analysis",
        term="2026F",
        name_ko="시계열데이터분석및실습",
        name_en="Time Series Data Analysis and Practice",
        professor_id="N",
        lectures_per_week=2,
        default_duration_min=120,
        total_weeks=15,
        expected_languages=("en", "ko"),
    )


def _write_canonical(tmp_path: Path, *, lecture):
    root = tmp_path / "canonical_v0001"
    root.mkdir()
    texts = (
        "Trend is the long-term direction. Forecasting uses past values.",
        "정상성은 평균과 분산이 시간에 따라 일정한 성질입니다. 과거 값을 사용해 미래를 예측할 수 있습니다.",
        "Mount Google Drive. 그리고 과제는 목요일까지 제출합니다.",
    )
    languages = ("en", "ko", "mixed")
    envelopes = ((0.0, 30.0), (20.0, 50.0), (40.0, 70.0))
    whole = "\n".join(texts)
    text_bytes = whole.encode("utf-8")
    text_sha = hashlib.sha256(text_bytes).hexdigest()
    (root / "canonical_transcript.txt").write_bytes(text_bytes)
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
                "segment_pk": f"seg_{i+1}",
                "segment_id": f"C{i+1:04d}",
                "start_sec": envelopes[i][0],
                "end_sec": envelopes[i][1],
                "language": languages[i],
                "canonical_text": texts[i],
                "pending_ambiguity_pks": [],
                "raw_preserving_ambiguity_pks": [],
            }
            for i in range(3)
        ],
        "text_artifact_file": "canonical_transcript.txt",
        "text_sha256": text_sha,
        "text": whole,
    }
    artifact_bytes = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    artifact_path = root / "canonical_transcript.json"
    artifact_path.write_bytes(artifact_bytes)
    return artifact_path, hashlib.sha256(artifact_bytes).hexdigest(), text_sha, texts


def _stage8_fixture(tmp_path: Path):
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
    artifact_path, artifact_sha, text_sha, texts = _write_canonical(tmp_path, lecture=lecture)
    canonical = repo.create_golden_transcript_version(
        lecture_pk=lecture.lecture_pk,
        raw_snapshot_hash="a" * 64,
        resolution_snapshot_hash="b" * 64,
        artifact_path=artifact_path,
        sha256=artifact_sha,
        producer_version="stage751-canonical-v1",
    )
    claim_run, reused = repo.create_claim_extraction_run(
        lecture_pk=lecture.lecture_pk,
        canonical_pk=canonical.golden_pk,
        canonical_sha256=artifact_sha,
        canonical_text_sha256=text_sha,
        contract_version="stage82-claim-extraction-v1",
        extractor_version="stage821-atomic-claim-extractor-v1",
        input_hash="c" * 64,
    )
    assert reused is False
    doc = load_canonical_evidence_document(canonical)

    specs = [
        ("C0001-001", "DEFINITION", "Trend is the long-term direction.", "en", "trend", "C0001"),
        ("C0002-001", "DEFINITION", "정상성은 평균과 분산이 시간에 따라 일정한 성질입니다.", "ko", "stationarity", "C0002"),
        ("C0001-002", "EXPLANATION", "Forecasting uses past values.", "en", "forecasting", "C0001"),
        ("C0002-002", "EXPLANATION", "과거 값을 사용해 미래를 예측할 수 있습니다.", "ko", "forecasting", "C0002"),
        ("C0003-001", "PROCEDURE", "Mount Google Drive.", "mixed", "google drive access", "C0003"),
        ("C0003-002", "ADMINISTRATIVE", "과제는 목요일까지 제출합니다.", "ko", "assignment deadline", "C0003"),
    ]
    claims = []
    for claim_id, category, excerpt, lang, concept_key, segment_id in specs:
        claim = repo.create_atomic_claim(
            run_pk=claim_run.run_pk,
            claim_id=claim_id,
            claim_category=category,
            claim_text=excerpt,
            claim_status="EXTRACTED",
            source_language=lang,
            concept_key=concept_key,
            speaker_role="PROFESSOR",
        )
        location = doc.find_exact(excerpt=excerpt, segment_id=segment_id)
        repo.add_claim_evidence_span(
            claim_pk=claim.claim_pk,
            evidence_role="CLAIM_SUPPORT",
            source_type="CANONICAL_TRANSCRIPT",
            excerpt=location.excerpt,
            source_sha256=text_sha,
            canonical_pk=canonical.golden_pk,
            canonical_text_sha256=text_sha,
            segment_id=location.segment_id,
            start_char=location.start_char,
            end_char=location.end_char,
        )
        claims.append(claim)

    # Synthetic fixture: mark the fully grounded run complete without creating a provider model run.
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "UPDATE claim_extraction_runs SET status='COMPLETED', completed_at=? WHERE run_pk=?",
            ("2026-09-17T00:00:00+00:00", claim_run.run_pk),
        )
        conn.commit()
    finally:
        conn.close()

    evidence = {}
    for claim in claims:
        rows = []
        for ev in repo.list_claim_evidence_spans(claim.claim_pk):
            rows.append(
                {
                    "segment_id": ev.segment_id,
                    "start_char": ev.start_char,
                    "end_char": ev.end_char,
                    "excerpt": ev.excerpt,
                    "source_sha256": ev.source_sha256,
                }
            )
        evidence[claim.claim_pk] = rows
    snapshot_payload, snapshot_sha = build_claim_snapshot(
        claims,
        transcript_evidence=evidence,
        relations=(),
    )
    grouping_run, reused = repo.create_concept_grouping_run(
        lecture_pk=lecture.lecture_pk,
        claim_run_pk=claim_run.run_pk,
        claim_snapshot_sha256=snapshot_sha,
        contract_version="stage831-concept-grouping-v2",
        grouper_version="stage831-concept-grouper-v2",
        prompt_version="stage831-concept-grouping-v2",
        input_hash="d" * 64,
    )
    assert reused is False
    by_id = {c.claim_id: c for c in claims}
    groups_spec = [
        ("ACADEMIC_TREND", "Trend", "ACADEMIC", ["C0001-001"]),
        ("ACADEMIC_STATIONARITY", "Stationarity", "ACADEMIC", ["C0002-001"]),
        ("ACADEMIC_FORECASTING", "Forecasting", "ACADEMIC", ["C0001-002", "C0002-002"]),
        ("LAB_PROCEDURE_GOOGLE_DRIVE", "Google Drive Access", "LAB_PROCEDURE", ["C0003-001"]),
        ("ADMINISTRATIVE_ASSIGNMENT_DEADLINE", "Assignment Deadline", "ADMINISTRATIVE", ["C0003-002"]),
    ]
    groups = []
    for order, (concept_id, name, klass, claim_ids) in enumerate(groups_spec, start=1):
        group = repo.create_concept_group(
            grouping_run_pk=grouping_run.grouping_run_pk,
            concept_id=concept_id,
            display_name=name,
            normalized_name=name.lower(),
            concept_class=klass,
            sort_order=order,
        )
        groups.append(group)
        for member_order, claim_id in enumerate(claim_ids, start=1):
            repo.add_concept_group_membership(
                grouping_run_pk=grouping_run.grouping_run_pk,
                concept_pk=group.concept_pk,
                claim_pk=by_id[claim_id].claim_pk,
                member_order=member_order,
            )

    grouping_dir = tmp_path / "concept_grouping"
    grouping_dir.mkdir()
    grouping_artifact = grouping_dir / "concept_groups.json"
    grouping_payload = {
        "schema_version": "stage831-concept-groups-v2",
        "grouping_run_pk": grouping_run.grouping_run_pk,
        "claim_run_pk": claim_run.run_pk,
        "claim_snapshot_sha256": snapshot_sha,
        "claim_snapshot": snapshot_payload,
    }
    grouping_bytes = (json.dumps(grouping_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    grouping_artifact.write_bytes(grouping_bytes)
    grouping_sha = hashlib.sha256(grouping_bytes).hexdigest()
    repo.finalize_concept_grouping_run(
        grouping_run_pk=grouping_run.grouping_run_pk,
        model_run_pk=None,
        artifact_path=grouping_artifact,
        artifact_sha256=grouping_sha,
    )
    return repo, lecture, canonical, repo.get_claim_extraction_run(claim_run.run_pk), repo.get_concept_grouping_run(grouping_run.grouping_run_pk), claims, groups


def _create_note_run(repo, lecture, canonical, claim_run, grouping_run):
    source = build_note_source_snapshot(
        repo,
        claim_run_pk=claim_run.run_pk,
        grouping_run_pk=grouping_run.grouping_run_pk,
    )
    run, reused = repo.create_note_generation_run(
        lecture_pk=lecture.lecture_pk,
        canonical_pk=canonical.golden_pk,
        claim_run_pk=claim_run.run_pk,
        grouping_run_pk=grouping_run.grouping_run_pk,
        canonical_sha256=source.canonical_sha256,
        claim_snapshot_sha256=source.claim_snapshot_sha256,
        grouping_artifact_sha256=source.grouping_artifact_sha256,
        contract_version=NOTE_CONTRACT_VERSION,
        generator_version=NOTE_GENERATOR_VERSION,
        input_hash=source.source_hash,
    )
    assert reused is False
    return source, run


def _populate_valid_note(repo, run, groups, claims):
    ko_names = {
        "Trend": "추세",
        "Stationarity": "정상성",
        "Forecasting": "시계열 예측",
        "Google Drive Access": "Google Drive 접근",
        "Assignment Deadline": "과제 마감일",
    }
    claim_by_id = {c.claim_id: c for c in claims}
    group_claims = {
        "Trend": [claim_by_id["C0001-001"]],
        "Stationarity": [claim_by_id["C0002-001"]],
        "Forecasting": [claim_by_id["C0001-002"], claim_by_id["C0002-002"]],
        "Google Drive Access": [claim_by_id["C0003-001"]],
        "Assignment Deadline": [claim_by_id["C0003-002"]],
    }
    section_by_name = {}
    for group in groups:
        section = repo.create_note_concept_section(
            note_run_pk=run.note_run_pk,
            concept_pk=group.concept_pk,
            display_name_ko=ko_names[group.display_name],
            section_order=group.sort_order,
        )
        section_by_name[group.display_name] = section
        kind = "STEP" if group.concept_class == "LAB_PROCEDURE" else "BULLET"
        en = repo.add_note_summary_unit(
            note_run_pk=run.note_run_pk,
            section_pk=section.section_pk,
            pair_id="P001",
            language="EN",
            unit_type=kind,
            position=1,
            text={
                "Trend": "Trend describes the long-term direction of a time series.",
                "Stationarity": "Stationarity means that the mean and variance remain stable over time.",
                "Forecasting": "Time-series forecasting uses past observations to predict future values.",
                "Google Drive Access": "Mount Google Drive in the notebook before accessing files.",
                "Assignment Deadline": "The assignment is due on Thursday.",
            }[group.display_name],
        )
        ko = repo.add_note_summary_unit(
            note_run_pk=run.note_run_pk,
            section_pk=section.section_pk,
            pair_id="P001",
            language="KO",
            unit_type=kind,
            position=1,
            text={
                "Trend": "추세는 시계열의 장기적인 방향을 나타낸다.",
                "Stationarity": "정상성은 평균과 분산이 시간에 따라 안정적으로 유지되는 성질을 의미한다.",
                "Forecasting": "시계열 예측은 과거 관측값을 사용해 미래 값을 예측한다.",
                "Google Drive Access": "파일에 접근하기 전에 노트북에서 Google Drive를 마운트한다.",
                "Assignment Deadline": "과제 마감일은 목요일이다.",
            }[group.display_name],
        )
        for claim in group_claims[group.display_name]:
            repo.add_note_summary_unit_claim(
                note_run_pk=run.note_run_pk,
                summary_unit_pk=en.summary_unit_pk,
                claim_pk=claim.claim_pk,
            )
            repo.add_note_summary_unit_claim(
                note_run_pk=run.note_run_pk,
                summary_unit_pk=ko.summary_unit_pk,
                claim_pk=claim.claim_pk,
            )
            repo.add_note_claim_coverage(
                note_run_pk=run.note_run_pk,
                section_pk=section.section_pk,
                claim_pk=claim.claim_pk,
                coverage_status="USED_IN_SUMMARY",
            )
        if group.concept_class == "ACADEMIC":
            repo.add_note_ai_enrichment(
                note_run_pk=run.note_run_pk,
                section_pk=section.section_pk,
                position=1,
                text=f"{ko_names[group.display_name]}에 대한 추가적인 AI 보충 설명입니다.",
            )
    return section_by_name


def test_stage91_schema_v11_additive_migration_preserves_stage8_rows(tmp_path: Path):
    repo, _, _, claim_run, grouping_run, claims, _ = _stage8_fixture(tmp_path)
    db = repo.db_path
    before = [asdict(c) for c in repo.list_atomic_claims(claim_run.run_pk)]
    conn = sqlite3.connect(db)
    try:
        conn.execute("DROP TABLE note_ai_enrichments")
        conn.execute("DROP TABLE note_claim_coverage")
        conn.execute("DROP TABLE note_summary_unit_claims")
        conn.execute("DROP TABLE note_summary_units")
        conn.execute("DROP TABLE note_concept_sections")
        conn.execute("DROP TABLE note_generation_runs")
        conn.execute("UPDATE schema_meta SET value='10' WHERE key='schema_version'")
        conn.commit()
    finally:
        conn.close()
    initialize_database(db)
    assert SCHEMA_VERSION == 18
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "18"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {
            "note_generation_runs",
            "note_concept_sections",
            "note_summary_units",
            "note_summary_unit_claims",
            "note_claim_coverage",
            "note_ai_enrichments",
        } <= tables
    finally:
        conn.close()
    assert [asdict(c) for c in repo.list_atomic_claims(claim_run.run_pk)] == before
    assert repo.get_concept_grouping_run(grouping_run.grouping_run_pk) is not None


def test_stage91_source_snapshot_accepts_english_korean_and_mixed_claims(tmp_path: Path):
    repo, _, _, claim_run, grouping_run, _, _ = _stage8_fixture(tmp_path)
    source = build_note_source_snapshot(
        repo,
        claim_run_pk=claim_run.run_pk,
        grouping_run_pk=grouping_run.grouping_run_pk,
    )
    assert source.claim_count == 6
    assert source.group_count == 5
    assert source.membership_count == 6
    assert source.source_languages == ("en", "ko", "mixed")
    assert len(source.source_hash) == 64


def test_stage91_summary_support_is_concept_scoped_and_admin_ai_is_blocked(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    _, run = _create_note_run(repo, lecture, canonical, claim_run, grouping_run)
    trend_group = next(g for g in groups if g.display_name == "Trend")
    admin_group = next(g for g in groups if g.display_name == "Assignment Deadline")
    trend_section = repo.create_note_concept_section(
        note_run_pk=run.note_run_pk,
        concept_pk=trend_group.concept_pk,
        display_name_ko="추세",
        section_order=1,
    )
    admin_section = repo.create_note_concept_section(
        note_run_pk=run.note_run_pk,
        concept_pk=admin_group.concept_pk,
        display_name_ko="과제 마감일",
        section_order=2,
    )
    unit = repo.add_note_summary_unit(
        note_run_pk=run.note_run_pk,
        section_pk=trend_section.section_pk,
        pair_id="P001",
        language="EN",
        unit_type="BULLET",
        position=1,
        text="Trend is a long-term direction.",
    )
    korean_claim = next(c for c in claims if c.claim_id == "C0002-001")
    with pytest.raises(ValueError, match="section concept group"):
        repo.add_note_summary_unit_claim(
            note_run_pk=run.note_run_pk,
            summary_unit_pk=unit.summary_unit_pk,
            claim_pk=korean_claim.claim_pk,
        )
    with pytest.raises(ValueError, match="not allowed"):
        repo.add_note_ai_enrichment(
            note_run_pk=run.note_run_pk,
            section_pk=admin_section.section_pk,
            position=1,
            text="행정사항에 AI 설명을 추가하면 안 됩니다.",
        )


def test_stage91_finalize_requires_complete_pairs_identical_support_and_full_coverage(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    _, run = _create_note_run(repo, lecture, canonical, claim_run, grouping_run)
    sections = _populate_valid_note(repo, run, groups, claims)
    assert repo.validate_note_generation_run(run.note_run_pk)["coverage_count"] == 6

    # A fresh run with a changed identity can demonstrate pair mismatch rejection.
    source = build_note_source_snapshot(repo, claim_run_pk=claim_run.run_pk, grouping_run_pk=grouping_run.grouping_run_pk)
    bad_run, _ = repo.create_note_generation_run(
        lecture_pk=lecture.lecture_pk,
        canonical_pk=canonical.golden_pk,
        claim_run_pk=claim_run.run_pk,
        grouping_run_pk=grouping_run.grouping_run_pk,
        canonical_sha256=source.canonical_sha256,
        claim_snapshot_sha256=source.claim_snapshot_sha256,
        grouping_artifact_sha256=source.grouping_artifact_sha256,
        contract_version=NOTE_CONTRACT_VERSION,
        generator_version=NOTE_GENERATOR_VERSION,
        input_hash="f" * 64,
    )
    # Create every section, but intentionally map different EN/KO support in Forecasting.
    ko_names = {g.display_name: f"{g.display_name} KO" for g in groups}
    claim_by_id = {c.claim_id: c for c in claims}
    for g in groups:
        s = repo.create_note_concept_section(
            note_run_pk=bad_run.note_run_pk,
            concept_pk=g.concept_pk,
            display_name_ko=ko_names[g.display_name],
            section_order=g.sort_order,
        )
        en = repo.add_note_summary_unit(
            note_run_pk=bad_run.note_run_pk,
            section_pk=s.section_pk,
            pair_id="P001",
            language="EN",
            unit_type="BULLET",
            position=1,
            text="English",
        )
        ko = repo.add_note_summary_unit(
            note_run_pk=bad_run.note_run_pk,
            section_pk=s.section_pk,
            pair_id="P001",
            language="KO",
            unit_type="BULLET",
            position=1,
            text="한국어",
        )
        members = [m for m in repo.list_concept_group_memberships(grouping_run.grouping_run_pk) if m.concept_pk == g.concept_pk]
        member_claims = [repo.get_atomic_claim(m.claim_pk) for m in members]
        assert all(member_claims)
        for c in member_claims:
            repo.add_note_claim_coverage(
                note_run_pk=bad_run.note_run_pk,
                section_pk=s.section_pk,
                claim_pk=c.claim_pk,
                coverage_status="USED_IN_SUMMARY",
            )
        repo.add_note_summary_unit_claim(note_run_pk=bad_run.note_run_pk, summary_unit_pk=en.summary_unit_pk, claim_pk=member_claims[0].claim_pk)
        repo.add_note_summary_unit_claim(note_run_pk=bad_run.note_run_pk, summary_unit_pk=ko.summary_unit_pk, claim_pk=member_claims[-1].claim_pk)
        if g.concept_class == "ACADEMIC":
            repo.add_note_ai_enrichment(note_run_pk=bad_run.note_run_pk, section_pk=s.section_pk, position=1, text="AI 설명")
    with pytest.raises(ValueError, match="same supporting claims"):
        repo.validate_note_generation_run(bad_run.note_run_pk)


def test_stage91_audio_provenance_deduplicates_same_segment_but_never_merges_adjacent_chunks(tmp_path: Path):
    repo, _, _, _, grouping_run, _, groups = _stage8_fixture(tmp_path)
    forecasting = next(g for g in groups if g.display_name == "Forecasting")
    ranges = section_audio_evidence_ranges(
        repo,
        grouping_run_pk=grouping_run.grouping_run_pk,
        concept_pk=forecasting.concept_pk,
    )
    assert [(r.segment_id, r.start_sec, r.end_sec) for r in ranges] == [
        ("C0001", 0.0, 30.0),
        ("C0002", 20.0, 50.0),
    ]
    # The 10-second overlap remains visible as separate source chunks for audio navigation.
    assert len(ranges) == 2


def test_stage91_materializer_keeps_multilingual_support_and_clean_audio_ranges(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    _, run = _create_note_run(repo, lecture, canonical, claim_run, grouping_run)
    _populate_valid_note(repo, run, groups, claims)
    before_claims = [asdict(c) for c in repo.list_atomic_claims(claim_run.run_pk)]
    before_memberships = [asdict(m) for m in repo.list_concept_group_memberships(grouping_run.grouping_run_pk)]

    materializer = NoteDraftMaterializer(repository=repo, output_root=tmp_path / "notes" / "drafts")
    report = materializer.materialize(run.note_run_pk)
    assert report.reused is False
    assert report.section_count == 5
    assert report.claim_count == 6
    assert report.summary_pair_count == 5
    payload = json.loads(report.artifact_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == NOTE_ARTIFACT_SCHEMA
    assert payload["publication_status"] == "DRAFT_ONLY"
    forecasting = next(s for s in payload["sections"] if s["display_name_en"] == "Forecasting")
    assert {c["source_language"] for c in forecasting["summary_pairs"][0]["supporting_claims"]} == {"en", "ko"}
    assert [(r["segment_id"], r["start_sec"], r["end_sec"]) for r in forecasting["lecture_evidence"]] == [
        ("C0001", 0.0, 30.0),
        ("C0002", 20.0, 50.0),
    ]
    preview = report.preview_path.read_text(encoding="utf-8")
    assert "00:00–00:30 · C0001" in preview
    assert "00:20–00:50 · C0002" in preview
    assert "00:00–00:50" not in preview
    assert "Chunk-level evidence ranges; not exact sentence timestamps." in preview
    admin = next(s for s in payload["sections"] if s["concept_class"] == "ADMINISTRATIVE")
    assert admin["ai_enrichments"] == []
    assert [asdict(c) for c in repo.list_atomic_claims(claim_run.run_pk)] == before_claims
    assert [asdict(m) for m in repo.list_concept_group_memberships(grouping_run.grouping_run_pk)] == before_memberships

    reused = materializer.materialize(run.note_run_pk)
    assert reused.reused is True
    assert reused.artifact_sha256 == report.artifact_sha256
    assert reused.preview_sha256 == report.preview_sha256


def test_stage91_source_integrity_blocks_tampered_grouping_artifact(tmp_path: Path):
    repo, _, _, claim_run, grouping_run, _, _ = _stage8_fixture(tmp_path)
    path = Path(grouping_run.artifact_path)
    path.write_text(path.read_text(encoding="utf-8") + "tamper", encoding="utf-8")
    with pytest.raises(NoteFoundationError, match="SHA-256 mismatch"):
        build_note_source_snapshot(
            repo,
            claim_run_pk=claim_run.run_pk,
            grouping_run_pk=grouping_run.grouping_run_pk,
        )


def test_stage91_completed_draft_reuse_detects_artifact_tampering(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    _, run = _create_note_run(repo, lecture, canonical, claim_run, grouping_run)
    _populate_valid_note(repo, run, groups, claims)
    materializer = NoteDraftMaterializer(repository=repo, output_root=tmp_path / "notes" / "drafts")
    report = materializer.materialize(run.note_run_pk)
    report.preview_path.write_text(report.preview_path.read_text(encoding="utf-8") + "tamper\n", encoding="utf-8")
    with pytest.raises(NoteFoundationError, match="preview is missing or has been modified"):
        materializer.materialize(run.note_run_pk)
