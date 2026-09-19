from __future__ import annotations

from pathlib import Path
import importlib.util
import sqlite3

from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.publication.obsidian import (
    PUBLICATION_CONTRACT_VERSION,
    OBSIDIAN_RENDERER_VERSION,
    ObsidianPublisher,
)
from lecturevault.verification.resolution import VerificationResolutionPlanner, TargetedResolutionReverifier
from lecturevault.verification.semantic import IndependentSemanticVerificationProcessor

_stage103_path = Path(__file__).with_name("test_stage103_verification_resolution.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_stage11_fixture", _stage103_path)
_stage103 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage103)
_completed_note_fixture = _stage103._completed_note_fixture
FakeVerifier = _stage103.FakeVerifier
_add_primary = _stage103._add_primary
_config = _stage103._config


def _completed_resolution_fixture(tmp_path: Path):
    repo, lecture, _, _, _, _, _, note_run, _ = _completed_note_fixture(tmp_path)
    _add_primary(repo, lecture, tmp_path)
    source_backend = FakeVerifier(
        tmp_path / "cache-source",
        resource_verdicts={"ACADEMIC_TREND": "PARTIALLY_SUPPORTED"},
        ai_verdicts={("ACADEMIC_STATIONARITY", "A001"): "PARTIALLY_SUPPORTED"},
    )
    source = IndependentSemanticVerificationProcessor(
        repository=repo,
        config=_config(),
        backend=source_backend,
        output_root=tmp_path / "verification",
    ).verify(lecture_id=lecture.lecture_id, note_run_pk=note_run.note_run_pk)
    plan = VerificationResolutionPlanner(repository=repo, output_root=tmp_path / "resolution").plan(
        source_verification_run_pk=source.verification_run_pk
    )
    keep = next(r for r in repo.list_verification_resolutions(plan.resolution_run_pk) if r.action == "KEEP_HOLD")
    repo.set_verification_resolution(resolution_pk=keep.resolution_pk, approval_state="APPLIED")
    report = TargetedResolutionReverifier(
        repository=repo,
        config=_config(),
        backend=FakeVerifier(tmp_path / "cache-target"),
        verification_output_root=tmp_path / "verification",
        note_output_root=tmp_path / "notes" / "drafts",
        resolution_output_root=tmp_path / "verification_resolution",
    ).run(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    assert report.final_status == "READY_WITH_HELD_SECTIONS"
    return repo, lecture, note_run, plan, report


def test_stage11_schema_v15_and_publication_tables(tmp_path: Path):
    repo, *_ = _completed_note_fixture(tmp_path)
    assert SCHEMA_VERSION == 15
    conn = sqlite3.connect(repo.db_path)
    try:
        assert conn.execute("SELECT value FROM schema_meta WHERE key='schema_version'").fetchone()[0] == "15"
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"note_publication_runs", "published_notes"} <= tables
    finally:
        conn.close()


def test_stage11_publish_filters_hold_and_omitted_ai_and_preserves_audio_ranges(tmp_path: Path):
    repo, lecture, _, plan, report = _completed_resolution_fixture(tmp_path)
    resolved_sections = {s.concept_id: s for s in repo.list_note_concept_sections(report.resolved_note_run_pk)}
    held = resolved_sections["ACADEMIC_TREND"]
    ready = resolved_sections["ACADEMIC_STATIONARITY"]
    held_summary = next(u.text for u in repo.list_note_summary_units(report.resolved_note_run_pk) if u.section_pk == held.section_pk and u.language == "EN")
    omitted_ai_text = next(e.text for e in repo.list_note_ai_enrichments(report.resolved_note_run_pk) if e.section_pk == ready.section_pk)

    pub = ObsidianPublisher(repository=repo, vault_path=tmp_path / "vault").publish(
        lecture_id=lecture.lecture_id,
        resolution_run_pk=plan.resolution_run_pk,
    )
    text = pub.output_path.read_text(encoding="utf-8")
    assert pub.publication_status == "READY_WITH_HELD_SECTIONS"
    assert pub.held_section_count == 1
    assert "## Held for Review" in text
    assert f"### {held.display_name_en} · {held.display_name_ko}" in text
    assert held_summary not in text
    assert f"### {ready.display_name_en} · {ready.display_name_ko}" in text
    assert omitted_ai_text not in text
    assert "Chunk-level evidence ranges; not exact sentence timestamps." in text
    assert "· C000" in text
    assert "source_note_run_pk:" in text
    assert "[reused:verificationresult_" not in text


def test_stage11_identical_publish_reuses_without_writing(tmp_path: Path):
    repo, lecture, _, plan, _ = _completed_resolution_fixture(tmp_path)
    publisher = ObsidianPublisher(repository=repo, vault_path=tmp_path / "vault")
    first = publisher.publish(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    before = first.output_path.stat().st_mtime_ns
    second = publisher.publish(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    assert first.output_path == second.output_path
    assert first.content_sha256 == second.content_sha256
    assert second.reused is True
    assert second.wrote_file is False
    assert second.output_path.stat().st_mtime_ns == before
    assert len(repo.list_published_notes(lecture.lecture_pk)) == 1


def test_stage11_user_edit_never_overwritten_and_creates_v002(tmp_path: Path):
    repo, lecture, _, plan, _ = _completed_resolution_fixture(tmp_path)
    publisher = ObsidianPublisher(repository=repo, vault_path=tmp_path / "vault")
    first = publisher.publish(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    original = first.output_path.read_text(encoding="utf-8")
    first.output_path.write_text(original + "\nUSER EDIT MUST SURVIVE\n", encoding="utf-8")

    second = publisher.publish(lecture_id=lecture.lecture_id, resolution_run_pk=plan.resolution_run_pk)
    assert second.reused is False
    assert second.wrote_file is True
    assert second.version_number == 2
    assert second.output_path.name.endswith("__v002.md")
    assert "USER EDIT MUST SURVIVE" in first.output_path.read_text(encoding="utf-8")
    assert "USER EDIT MUST SURVIVE" not in second.output_path.read_text(encoding="utf-8")
    assert len(repo.list_published_notes(lecture.lecture_pk)) == 2


def test_stage11_versions_are_frozen():
    assert PUBLICATION_CONTRACT_VERSION == "stage111-target-scoped-publication-v2"
    assert OBSIDIAN_RENDERER_VERSION == "stage112-obsidian-writer-v1"



def test_stage111_versions_are_scoped_per_publication_target(tmp_path: Path):
    repo, lecture, _, plan, _ = _completed_resolution_fixture(tmp_path)

    first_target = ObsidianPublisher(repository=repo, vault_path=tmp_path / "vault-a").publish(
        lecture_id=lecture.lecture_id,
        resolution_run_pk=plan.resolution_run_pk,
    )
    second_target = ObsidianPublisher(repository=repo, vault_path=tmp_path / "vault-b").publish(
        lecture_id=lecture.lecture_id,
        resolution_run_pk=plan.resolution_run_pk,
    )

    assert first_target.version_number == 1
    assert first_target.output_path.name == f"{lecture.lecture_id}.md"
    assert second_target.version_number == 1
    assert second_target.output_path.name == f"{lecture.lecture_id}.md"
    notes = repo.list_published_notes(lecture.lecture_pk)
    assert [n.version_number for n in notes] == [1, 1]
    assert len({n.output_path for n in notes}) == 2


def test_stage111_v14_publication_migration_preserves_rows_and_removes_global_unique(tmp_path: Path):
    repo, lecture, _, plan, _ = _completed_resolution_fixture(tmp_path)
    published = ObsidianPublisher(repository=repo, vault_path=tmp_path / "legacy-vault").publish(
        lecture_id=lecture.lecture_id,
        resolution_run_pk=plan.resolution_run_pk,
    )

    conn = sqlite3.connect(repo.db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM published_notes WHERE published_note_pk=?",
            (published.published_note_pk,),
        ).fetchone()
        assert row is not None
        values = tuple(row[k] for k in row.keys())
        conn.execute("DROP TABLE published_notes")
        conn.execute(
            """
            CREATE TABLE published_notes (
                published_note_pk TEXT PRIMARY KEY,
                publication_run_pk TEXT NOT NULL REFERENCES note_publication_runs(publication_run_pk) ON DELETE RESTRICT,
                lecture_pk TEXT NOT NULL REFERENCES lectures(lecture_pk) ON DELETE RESTRICT,
                version_number INTEGER NOT NULL CHECK (version_number > 0),
                output_path TEXT NOT NULL UNIQUE,
                content_sha256 TEXT NOT NULL CHECK (length(content_sha256) = 64),
                source_input_hash TEXT NOT NULL CHECK (length(source_input_hash) = 64),
                publication_status TEXT NOT NULL CHECK (publication_status IN ('READY', 'READY_WITH_WARNINGS', 'READY_WITH_HELD_SECTIONS')),
                held_section_count INTEGER NOT NULL CHECK (held_section_count >= 0),
                warning_count INTEGER NOT NULL CHECK (warning_count >= 0),
                created_at TEXT NOT NULL,
                UNIQUE(lecture_pk, version_number)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO published_notes(
                published_note_pk, publication_run_pk, lecture_pk, version_number, output_path,
                content_sha256, source_input_hash, publication_status, held_section_count,
                warning_count, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )
        conn.execute("UPDATE schema_meta SET value='14' WHERE key='schema_version'")
        conn.commit()
    finally:
        conn.close()

    initialize_database(repo.db_path)

    conn = sqlite3.connect(repo.db_path)
    try:
        assert conn.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()[0] == "15"
        sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='published_notes'"
        ).fetchone()[0]
        assert "UNIQUE(lecture_pk, version_number)" not in sql.replace("\n", " ")
        preserved = conn.execute(
            "SELECT version_number, output_path, content_sha256 FROM published_notes WHERE published_note_pk=?",
            (published.published_note_pk,),
        ).fetchone()
        assert preserved is not None
        assert preserved[0] == 1
        assert Path(preserved[1]) == published.output_path
        assert preserved[2] == published.content_sha256
    finally:
        conn.close()
