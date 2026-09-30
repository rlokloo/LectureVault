from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import importlib.util
import sqlite3

import pytest

from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.notes.foundation import NoteDraftMaterializer
from lecturevault.verification.foundation import (
    VERIFICATION_CONTRACT_VERSION,
    VERIFICATION_VERIFIER_VERSION,
    VerificationFoundationError,
    VerificationFoundationMaterializer,
    build_verification_source_snapshot,
    summary_pair_target_pk,
)


_fixture_path = Path(__file__).with_name("test_stage91_note_foundation.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage91_verification_fixture", _fixture_path)
_stage91 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage91)
_stage8_fixture = _stage91._stage8_fixture
_create_note_run = _stage91._create_note_run
_populate_valid_note = _stage91._populate_valid_note


def _completed_note_fixture(tmp_path: Path):
    repo, lecture, canonical, claim_run, grouping_run, claims, groups = _stage8_fixture(tmp_path)
    _, note_run = _create_note_run(repo, lecture, canonical, claim_run, grouping_run)
    _populate_valid_note(repo, note_run, groups, claims)
    report = NoteDraftMaterializer(
        repository=repo,
        output_root=tmp_path / "notes" / "drafts",
    ).materialize(note_run.note_run_pk)
    completed = repo.get_note_generation_run(note_run.note_run_pk)
    assert completed and completed.status == "COMPLETED"
    return repo, lecture, canonical, claim_run, grouping_run, claims, groups, completed, report


def _create_verification_run(repo, note_run):
    source = build_verification_source_snapshot(repo, note_run_pk=note_run.note_run_pk)
    run, reused = repo.create_verification_run(
        lecture_pk=source.lecture_pk,
        canonical_pk=source.canonical_pk,
        claim_run_pk=source.claim_run_pk,
        grouping_run_pk=source.grouping_run_pk,
        note_run_pk=source.note_run_pk,
        canonical_sha256=source.canonical_sha256,
        claim_snapshot_sha256=source.claim_snapshot_sha256,
        grouping_artifact_sha256=source.grouping_artifact_sha256,
        note_artifact_sha256=source.note_artifact_sha256,
        note_preview_sha256=source.note_preview_sha256,
        contract_version=VERIFICATION_CONTRACT_VERSION,
        verifier_version=VERIFICATION_VERIFIER_VERSION,
        input_hash=source.source_hash,
    )
    assert reused is False
    return source, run


def _populate_supported_verification(repo, run, *, verdict_overrides=None, ai_overrides=None):
    verdict_overrides = verdict_overrides or {}
    ai_overrides = ai_overrides or {}
    note_run_pk = run.note_run_pk
    claims = repo.list_atomic_claims(run.claim_run_pk)
    units = repo.list_note_summary_units(note_run_pk)
    links = repo.list_note_summary_unit_claims(note_run_pk)
    enrichments = repo.list_note_ai_enrichments(note_run_pk)
    support_by_unit = {}
    for link in links:
        support_by_unit.setdefault(link.summary_unit_pk, []).append(link.claim_pk)

    results = {}
    for claim in claims:
        verdict = verdict_overrides.get(("CLAIM_GROUNDING", claim.claim_pk), "SUPPORTED")
        result = repo.add_verification_result(
            verification_run_pk=run.verification_run_pk,
            target_type="ATOMIC_CLAIM",
            target_pk=claim.claim_pk,
            dimension="CLAIM_GROUNDING",
            verdict=verdict,
            rationale=f"Canonical grounding check for {claim.claim_id}",
            verification_basis="CANONICAL_TRANSCRIPT",
        )
        ev = next(
            item
            for item in repo.list_claim_evidence_spans(claim.claim_pk)
            if item.source_type == "CANONICAL_TRANSCRIPT" and item.evidence_role == "CLAIM_SUPPORT"
        )
        repo.add_verification_evidence(
            verification_run_pk=run.verification_run_pk,
            result_pk=result.result_pk,
            evidence_role="SUPPORTING" if verdict == "SUPPORTED" else "CONFLICTING",
            source_type="CANONICAL_TRANSCRIPT",
            claim_evidence_pk=ev.evidence_pk,
        )
        results[("CLAIM_GROUNDING", claim.claim_pk)] = result

    for unit in [u for u in units if u.language == "EN"]:
        verdict = verdict_overrides.get(("SUMMARY_GROUNDING", unit.summary_unit_pk), "SUPPORTED")
        result = repo.add_verification_result(
            verification_run_pk=run.verification_run_pk,
            target_type="SUMMARY_UNIT",
            target_pk=unit.summary_unit_pk,
            dimension="SUMMARY_GROUNDING",
            verdict=verdict,
            rationale=f"Summary grounding check for {unit.summary_unit_pk}",
            verification_basis="ATOMIC_CLAIMS",
        )
        for claim_pk in support_by_unit[unit.summary_unit_pk]:
            repo.add_verification_evidence(
                verification_run_pk=run.verification_run_pk,
                result_pk=result.result_pk,
                evidence_role="SUPPORTING" if verdict == "SUPPORTED" else "CONFLICTING",
                source_type="ATOMIC_CLAIM",
                claim_pk=claim_pk,
            )
        results[("SUMMARY_GROUNDING", unit.summary_unit_pk)] = result

    by_pair = {}
    for unit in units:
        by_pair.setdefault((unit.section_pk, unit.pair_id), []).append(unit)
    for (section_pk, pair_id), members in by_pair.items():
        target = summary_pair_target_pk(section_pk, pair_id)
        verdict = verdict_overrides.get(("TRANSLATION_ALIGNMENT", target), "SUPPORTED")
        result = repo.add_verification_result(
            verification_run_pk=run.verification_run_pk,
            target_type="SUMMARY_PAIR",
            target_pk=target,
            dimension="TRANSLATION_ALIGNMENT",
            verdict=verdict,
            rationale=f"Bilingual alignment check for {pair_id}",
            verification_basis="BILINGUAL_ALIGNMENT",
        )
        for unit in members:
            repo.add_verification_evidence(
                verification_run_pk=run.verification_run_pk,
                result_pk=result.result_pk,
                evidence_role="SUPPORTING" if verdict == "SUPPORTED" else "CONFLICTING",
                source_type="NOTE_SUMMARY_UNIT",
                summary_unit_pk=unit.summary_unit_pk,
            )
        results[("TRANSLATION_ALIGNMENT", target)] = result

    for enrichment in enrichments:
        verdict = ai_overrides.get(enrichment.enrichment_pk, "SUPPORTED")
        result = repo.add_verification_result(
            verification_run_pk=run.verification_run_pk,
            target_type="AI_ENRICHMENT",
            target_pk=enrichment.enrichment_pk,
            dimension="AI_ENRICHMENT_VERIFICATION",
            verdict=verdict,
            rationale=f"Independent model check for {enrichment.enrichment_pk}",
            verification_basis="INDEPENDENT_MODEL_CHECK",
        )
        repo.add_verification_evidence(
            verification_run_pk=run.verification_run_pk,
            result_pk=result.result_pk,
            evidence_role="SUPPORTING" if verdict == "SUPPORTED" else "CONFLICTING",
            source_type="AI_ENRICHMENT",
            enrichment_pk=enrichment.enrichment_pk,
        )
        results[("AI_ENRICHMENT_VERIFICATION", enrichment.enrichment_pk)] = result
    return results


def _add_primary_resource_fixture(repo, lecture, tmp_path: Path):
    resource_pk = "resource_verify_primary"
    version_pk = "resourcever_verify_primary"
    block_pk = "resourceblock_verify_primary"
    now = "2026-09-18T00:00:00+00:00"
    conn = sqlite3.connect(repo.db_path)
    try:
        conn.execute(
            """
            INSERT INTO resources(resource_pk, course_pk, resource_type, file_path_or_url,
                                  file_name, mime_type, sha256, parse_status, indexed_at, created_at)
            VALUES (?, ?, 'LECTURE_SLIDE', ?, 'verify.pptx', 'application/vnd.ms-powerpoint', ?, 'PARSED', ?, ?)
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
            (version_pk, resource_pk, "2" * 64, str(tmp_path / "preserved.pptx"), str(tmp_path / "parsed.json"), now, now),
        )
        conn.execute(
            """
            INSERT INTO resource_blocks(block_pk, version_pk, resource_pk, block_id, ordinal,
                                        block_type, locator_json, text, metadata_json, created_at)
            VALUES (?, ?, ?, 'B001', 0, 'TEXT', '{}', ?, '{}', ?)
            """,
            (block_pk, version_pk, resource_pk, "Primary slide says a conflicting statement.", now),
        )
        conn.execute(
            """
            INSERT INTO lecture_resource_bindings(binding_pk, lecture_pk, resource_pk, version_pk,
                                                  role, selected_by, created_at, updated_at)
            VALUES ('binding_verify_primary', ?, ?, ?, 'PRIMARY', 'USER', ?, ?)
            """,
            (lecture.lecture_pk, resource_pk, version_pk, now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return resource_pk, version_pk, block_pk


def test_stage101_schema_v12_additive_migration_preserves_stage9_note_rows(tmp_path: Path):
    repo, _, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    before_sections = [asdict(row) for row in repo.list_note_concept_sections(note_run.note_run_pk)]
    db = repo.db_path
    conn = sqlite3.connect(db)
    try:
        for table in (
            "publication_gate_blockers",
            "publication_gates",
            "verification_evidence",
            "verification_results",
            "verification_runs",
        ):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.execute("UPDATE schema_meta SET value='11' WHERE key='schema_version'")
        conn.commit()
    finally:
        conn.close()
    initialize_database(db)
    assert SCHEMA_VERSION == 22
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "22"
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {
            "verification_runs",
            "verification_results",
            "verification_evidence",
            "publication_gates",
            "publication_gate_blockers",
        } <= tables
    finally:
        conn.close()
    assert [asdict(row) for row in repo.list_note_concept_sections(note_run.note_run_pk)] == before_sections


def test_stage101_source_snapshot_accepts_multilingual_draft_and_detects_tampering(tmp_path: Path):
    repo, _, _, _, _, _, _, note_run, report = _completed_note_fixture(tmp_path)
    source = build_verification_source_snapshot(repo, note_run_pk=note_run.note_run_pk)
    assert source.claim_count == 6
    assert source.section_count == 5
    assert source.summary_pair_count == 5
    assert source.source_languages == ("en", "ko", "mixed")
    assert len(source.source_hash) == 64
    report.preview_path.write_text(report.preview_path.read_text(encoding="utf-8") + "tamper\n", encoding="utf-8")
    with pytest.raises(VerificationFoundationError, match="preview artifact SHA-256 mismatch"):
        build_verification_source_snapshot(repo, note_run_pk=note_run.note_run_pk)


def test_stage101_target_dimension_and_evidence_scope_guards(tmp_path: Path):
    repo, _, _, _, _, claims, _, note_run, _ = _completed_note_fixture(tmp_path)
    _, run = _create_verification_run(repo, note_run)
    en_unit = next(u for u in repo.list_note_summary_units(note_run.note_run_pk) if u.language == "EN")
    with pytest.raises(ValueError, match="cannot target"):
        repo.add_verification_result(
            verification_run_pk=run.verification_run_pk,
            target_type="SUMMARY_UNIT",
            target_pk=en_unit.summary_unit_pk,
            dimension="CLAIM_GROUNDING",
            verdict="SUPPORTED",
            rationale="wrong target",
            verification_basis="CANONICAL_TRANSCRIPT",
        )
    claim = claims[0]
    result = repo.add_verification_result(
        verification_run_pk=run.verification_run_pk,
        target_type="ATOMIC_CLAIM",
        target_pk=claim.claim_pk,
        dimension="CLAIM_GROUNDING",
        verdict="SUPPORTED",
        rationale="grounded",
        verification_basis="CANONICAL_TRANSCRIPT",
    )
    wrong_ev = next(iter(repo.list_claim_evidence_spans(claims[1].claim_pk)))
    with pytest.raises(ValueError, match="target atomic claim"):
        repo.add_verification_evidence(
            verification_run_pk=run.verification_run_pk,
            result_pk=result.result_pk,
            evidence_role="SUPPORTING",
            source_type="CANONICAL_TRANSCRIPT",
            claim_evidence_pk=wrong_ev.evidence_pk,
        )


def test_stage101_complete_supported_verification_produces_ready_gate_and_reuses(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    source, run = _create_verification_run(repo, note_run)
    _populate_supported_verification(repo, run)
    counts = repo.validate_verification_run(run.verification_run_pk)
    assert counts["claim_count"] == 6
    assert counts["summary_pair_count"] == 5
    materializer = VerificationFoundationMaterializer(
        repository=repo,
        output_root=tmp_path / "verification",
    )
    first = materializer.materialize(run.verification_run_pk)
    assert first.reused is False
    assert first.note_gate_status == "READY"
    assert first.held_section_count == 0
    assert first.omitted_ai_enrichment_count == 0
    payload = __import__("json").loads(first.gate_path.read_text(encoding="utf-8"))
    assert payload["note_gate_status"] == "READY"
    second = materializer.materialize(run.verification_run_pk)
    assert second.reused is True
    assert second.report_sha256 == first.report_sha256
    assert second.gate_sha256 == first.gate_sha256


def test_stage101_selective_hold_and_ai_omit_do_not_block_safe_sections(tmp_path: Path):
    repo, _, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _, run = _create_verification_run(repo, note_run)
    sections = repo.list_note_concept_sections(note_run.note_run_pk)
    units = repo.list_note_summary_units(note_run.note_run_pk)
    target_section = next(s for s in sections if s.display_name_en == "Trend")
    target_en = next(u for u in units if u.section_pk == target_section.section_pk and u.language == "EN")
    enrichment = next(e for e in repo.list_note_ai_enrichments(note_run.note_run_pk) if e.section_pk != target_section.section_pk)
    _populate_supported_verification(
        repo,
        run,
        verdict_overrides={("SUMMARY_GROUNDING", target_en.summary_unit_pk): "PARTIALLY_SUPPORTED"},
        ai_overrides={enrichment.enrichment_pk: "CONTRADICTED"},
    )
    report = VerificationFoundationMaterializer(
        repository=repo,
        output_root=tmp_path / "verification",
    ).materialize(run.verification_run_pk)
    assert report.note_gate_status == "READY_WITH_HELD_SECTIONS"
    assert report.held_section_count == 1
    assert report.omitted_ai_enrichment_count == 1
    gates = repo.list_publication_gates(run.verification_run_pk)
    assert next(g for g in gates if g.target_type == "CONCEPT_SECTION" and g.target_pk == target_section.section_pk).gate_status == "HOLD"
    assert next(g for g in gates if g.target_type == "AI_ENRICHMENT" and g.target_pk == enrichment.enrichment_pk).gate_status == "OMIT"
    safe_sections = [g for g in gates if g.target_type == "CONCEPT_SECTION" and g.target_pk != target_section.section_pk]
    assert all(g.gate_status == "READY" for g in safe_sections)


def test_stage101_resource_conflict_can_hold_section_while_claim_grounding_is_supported(tmp_path: Path):
    repo, lecture, _, _, _, claims, _, note_run, _ = _completed_note_fixture(tmp_path)
    _, run = _create_verification_run(repo, note_run)
    results = _populate_supported_verification(repo, run)
    claim = claims[0]
    assert results[("CLAIM_GROUNDING", claim.claim_pk)].verdict == "SUPPORTED"
    resource_pk, version_pk, block_pk = _add_primary_resource_fixture(repo, lecture, tmp_path)
    conflict = repo.add_verification_result(
        verification_run_pk=run.verification_run_pk,
        target_type="ATOMIC_CLAIM",
        target_pk=claim.claim_pk,
        dimension="RESOURCE_CONSISTENCY",
        verdict="CONTRADICTED",
        rationale="PRIMARY slide conflicts with the grounded lecture statement.",
        verification_basis="PRIMARY_RESOURCE",
    )
    repo.add_verification_evidence(
        verification_run_pk=run.verification_run_pk,
        result_pk=conflict.result_pk,
        evidence_role="SUPPORTING",
        source_type="ATOMIC_CLAIM",
        claim_pk=claim.claim_pk,
    )
    repo.add_verification_evidence(
        verification_run_pk=run.verification_run_pk,
        result_pk=conflict.result_pk,
        evidence_role="CONFLICTING",
        source_type="PRIMARY_RESOURCE_BLOCK",
        resource_pk=resource_pk,
        version_pk=version_pk,
        block_pk=block_pk,
    )
    report = VerificationFoundationMaterializer(
        repository=repo,
        output_root=tmp_path / "verification",
    ).materialize(run.verification_run_pk)
    assert report.note_gate_status == "READY_WITH_HELD_SECTIONS"
    assert report.held_section_count == 1


def test_stage101_missing_mandatory_dimension_blocks_finalization(tmp_path: Path):
    repo, _, _, _, _, claims, _, note_run, _ = _completed_note_fixture(tmp_path)
    _, run = _create_verification_run(repo, note_run)
    claim = claims[0]
    result = repo.add_verification_result(
        verification_run_pk=run.verification_run_pk,
        target_type="ATOMIC_CLAIM",
        target_pk=claim.claim_pk,
        dimension="CLAIM_GROUNDING",
        verdict="SUPPORTED",
        rationale="only one result exists",
        verification_basis="CANONICAL_TRANSCRIPT",
    )
    ev = next(iter(repo.list_claim_evidence_spans(claim.claim_pk)))
    repo.add_verification_evidence(
        verification_run_pk=run.verification_run_pk,
        result_pk=result.result_pk,
        evidence_role="SUPPORTING",
        source_type="CANONICAL_TRANSCRIPT",
        claim_evidence_pk=ev.evidence_pk,
    )
    with pytest.raises(ValueError, match="Incomplete CLAIM_GROUNDING verification coverage"):
        repo.validate_verification_run(run.verification_run_pk)


def test_stage101_korean_source_claim_is_verified_without_english_only_constraint(tmp_path: Path):
    repo, _, _, _, _, claims, _, note_run, _ = _completed_note_fixture(tmp_path)
    _, run = _create_verification_run(repo, note_run)
    ko_claim = next(claim for claim in claims if claim.source_language == "ko")
    result = repo.add_verification_result(
        verification_run_pk=run.verification_run_pk,
        target_type="ATOMIC_CLAIM",
        target_pk=ko_claim.claim_pk,
        dimension="CLAIM_GROUNDING",
        verdict="SUPPORTED",
        rationale="한국어 원 발화의 의미가 Canonical 근거에 의해 직접 지지된다.",
        verification_basis="CANONICAL_TRANSCRIPT",
    )
    ev = next(iter(repo.list_claim_evidence_spans(ko_claim.claim_pk)))
    stored = repo.add_verification_evidence(
        verification_run_pk=run.verification_run_pk,
        result_pk=result.result_pk,
        evidence_role="SUPPORTING",
        source_type="CANONICAL_TRANSCRIPT",
        claim_evidence_pk=ev.evidence_pk,
    )
    assert stored.result_pk == result.result_pk
    assert result.verdict == "SUPPORTED"


def test_stage101_all_held_sections_produce_note_hold(tmp_path: Path):
    repo, _, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _, run = _create_verification_run(repo, note_run)
    overrides = {
        ("SUMMARY_GROUNDING", unit.summary_unit_pk): "INSUFFICIENT_EVIDENCE"
        for unit in repo.list_note_summary_units(note_run.note_run_pk)
        if unit.language == "EN"
    }
    _populate_supported_verification(repo, run, verdict_overrides=overrides)
    report = VerificationFoundationMaterializer(
        repository=repo,
        output_root=tmp_path / "verification",
    ).materialize(run.verification_run_pk)
    assert report.held_section_count == 5
    assert report.note_gate_status == "HOLD"
