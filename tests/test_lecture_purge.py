from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path
import sqlite3

from lecturevault.config import CourseConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.maintenance.purge import LecturePurgeService
from lecturevault.search.corpus import SearchCorpusBuilder


_stage112_path = Path(__file__).with_name("test_stage112_concept_knowledge_graph.py")
_spec = importlib.util.spec_from_file_location("_lecturevault_purge_graph_fixture", _stage112_path)
_stage112 = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_stage112)
_graph = _stage112._graph


def _course() -> CourseConfig:
    return CourseConfig(
        code="TSDA",
        slug="time_series_data_analysis",
        term="2026F",
        name_ko="시계열데이터분석및실습",
        name_en="Time Series Data Analysis and Practice",
        professor_id="Professor N",
        lectures_per_week=2,
        default_duration_min=120,
        total_weeks=15,
        current_week=2,
    )


def _complete_pipeline_with_graph(repo, lecture, graph_run_pk: str):
    run = repo.create_pipeline_run(
        lecture_pk=lecture.lecture_pk,
        contract_version="stage121-artifact-aware-pipeline-v1",
        mode="STANDARD",
        vault_path=Path(repo.db_path).parent / "vault",
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    steps = repo.initialize_pipeline_steps(run.pipeline_run_pk, ["CONCEPT_GRAPH_BUILD"])
    step = repo.start_pipeline_step(steps[0].pipeline_step_run_pk)
    repo.finish_pipeline_step(
        step.pipeline_step_run_pk,
        status="COMPLETED",
        output_kind="CONCEPT_GRAPH_RUN",
        output_pk=graph_run_pk,
        reused=False,
    )
    repo.update_pipeline_run_status(run.pipeline_run_pk, status="COMPLETED", completed=True)


def test_purge_dry_run_preserves_keep_lecture_and_makes_no_changes(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db = data_dir / "lecturevault.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    repo.ensure_course(_course())
    keep, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1, lecture_date=date(2026, 9, 10)
    )
    target, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=9001, lecture_date=date(2026, 9, 22)
    )
    audio_dir = data_dir / "audio" / "master"
    audio_dir.mkdir(parents=True)
    audio = audio_dir / f"{target.lecture_id}.wav"
    audio.write_bytes(b"RIFFtest")
    repo.register_finalized_recording(
        lecture_pk=target.lecture_pk,
        master_audio_path=audio,
        format="WAV",
        duration_sec=1.0,
        sample_rate=48000,
        channels=1,
        file_size=audio.stat().st_size,
        sha256="a" * 64,
        quality_status="NOT_EVALUATED",
    )

    service = LecturePurgeService(db_path=db, data_dir=data_dir)
    plan = service.plan(
        course_code="TSDA", term="2026F", keep_lecture_ids=[keep.lecture_id]
    )

    assert plan.keep_lecture_ids == (keep.lecture_id,)
    assert plan.purge_lecture_ids == (target.lecture_id,)
    assert plan.row_counts["lectures"] == 1
    assert plan.row_counts["recordings"] == 1
    assert audio.resolve() in plan.managed_paths
    assert repo.get_lecture(keep.lecture_id) is not None
    assert repo.get_lecture(target.lecture_id) is not None
    assert audio.exists()


def test_purge_execute_quarantines_managed_files_and_keeps_backup(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db = data_dir / "lecturevault.sqlite3"
    initialize_database(db)
    repo = LectureVaultRepository(db)
    repo.ensure_course(_course())
    keep, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1, lecture_date=date(2026, 9, 10)
    )
    target, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=9002, lecture_date=date(2026, 10, 4)
    )
    processing = data_dir / "audio" / "processing" / target.lecture_id
    processing.mkdir(parents=True)
    (processing / "manifest.json").write_text("{}\n", encoding="utf-8")

    service = LecturePurgeService(db_path=db, data_dir=data_dir)
    plan = service.plan(course_code="TSDA", term="2026F", keep_lecture_ids=[keep.lecture_id])
    result = service.execute(plan)

    assert result.backup_path.exists()
    assert result.quarantine_dir.exists()
    assert not processing.exists()
    assert (result.quarantine_dir / processing.relative_to(data_dir) / "manifest.json").exists()
    assert repo.get_lecture(keep.lecture_id) is not None
    assert repo.get_lecture(target.lecture_id) is None
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    with sqlite3.connect(result.backup_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM lectures WHERE lecture_id=?", (target.lecture_id,)).fetchone()[0] == 1


def test_purge_invalidates_contaminated_search_corpus_and_deep_provenance(tmp_path: Path):
    fixture_root = tmp_path / "fixture"
    fixture_root.mkdir()
    repo, target, _, _, _, graph = _graph(fixture_root, with_relation=True)
    _complete_pipeline_with_graph(repo, target, graph.graph_run_pk)
    corpus, reused = SearchCorpusBuilder(repo).build(course_code="TSDA", term="2026F")
    assert reused is False

    keep, _ = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=9999,
        lecture_date=date(2026, 10, 5),
    )
    with sqlite3.connect(repo.db_path) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            """
            INSERT INTO grounded_qa_sessions(
                qa_session_pk, search_corpus_run_pk, default_lecture_id,
                contract_version, status, created_at, updated_at, closed_at
            ) VALUES (?, ?, NULL, ?, 'ACTIVE', ?, ?, NULL)
            """,
            (
                "qasession_purge_test",
                corpus.search_corpus_run_pk,
                "stage1343-conversation-session-v3",
                "2026-10-05T00:00:00+00:00",
                "2026-10-05T00:00:00+00:00",
            ),
        )
        conn.commit()

    data_dir = Path(repo.db_path).parent
    service = LecturePurgeService(db_path=repo.db_path, data_dir=data_dir)
    plan = service.plan(course_code="TSDA", term="2026F", keep_lecture_ids=[keep.lecture_id])

    assert target.lecture_id in plan.purge_lecture_ids
    assert corpus.search_corpus_run_pk in plan.contaminated_search_corpus_run_pks
    assert plan.row_counts["concept_graph_runs"] >= 1
    assert plan.row_counts["search_corpus_runs"] == 1
    assert plan.row_counts["grounded_qa_sessions"] == 1

    service.execute(plan)

    assert repo.get_lecture(keep.lecture_id) is not None
    assert repo.get_lecture(target.lecture_id) is None
    with sqlite3.connect(repo.db_path) as conn:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT COUNT(*) FROM search_corpus_runs").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM grounded_qa_sessions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM concept_graph_runs WHERE lecture_pk=?", (target.lecture_pk,)).fetchone()[0] == 0
