from __future__ import annotations

from datetime import date
from pathlib import Path
import wave
from types import SimpleNamespace
import os

import pytest

from lecturevault.app import build_parser
from lecturevault.config import (
    AppConfig,
    AppPaths,
    CourseConfig,
    LoggingConfig,
    ObsidianConfig,
)
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import SCHEMA_VERSION, initialize_database
from lecturevault.pipeline.orchestrator import PIPELINE_STEPS
from lecturevault.review_console.models import LectureAudioSource, LectureListItem
from lecturevault.review_console.service import ReviewConsoleService


def _course() -> CourseConfig:
    return CourseConfig(
        code="TSDA", slug="tsda", term="2026F", name_ko="시계열", name_en="Time Series",
        professor_id="N", lectures_per_week=2, default_duration_min=120, total_weeks=15,
    )


def _app_config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        name="LectureVault",
        environment="test",
        paths=AppPaths(
            project_root=tmp_path,
            data_dir=tmp_path / "data",
            courses_dir=tmp_path / "courses",
            logs_dir=tmp_path / "logs",
            db_path=tmp_path / "lecturevault.sqlite3",
        ),
        logging=LoggingConfig(),
        obsidian=ObsidianConfig(vault_path=tmp_path / "vault", lecture_notes_dir="LectureVault"),
    )


def _repo(tmp_path: Path):
    config = _app_config(tmp_path)
    initialize_database(config.paths.db_path)
    repo = LectureVaultRepository(config.paths.db_path)
    repo.ensure_course(_course())
    return config, repo


def test_stage1221_keeps_schema_v18_and_lists_lectures_newest_first(tmp_path: Path):
    _, repo = _repo(tmp_path)
    first, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1,
        lecture_date=date(2026, 9, 10), create_pipeline_job=False,
    )
    second, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=2,
        lecture_date=date(2026, 9, 12), create_pipeline_job=False,
    )
    assert SCHEMA_VERSION == 18
    assert [x.lecture_pk for x in repo.list_lectures(newest_first=True)] == [second.lecture_pk, first.lecture_pk]
    assert [x.lecture_pk for x in repo.list_lectures()] == [first.lecture_pk, second.lecture_pk]


def test_stage1221_service_exposes_master_audio_without_mutation(tmp_path: Path):
    config, repo = _repo(tmp_path)
    lecture, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1,
        lecture_date=date(2026, 9, 10), create_pipeline_job=False,
    )
    audio = tmp_path / "master.wav"
    audio.write_bytes(b"RIFFfake")
    repo.register_finalized_recording(
        lecture_pk=lecture.lecture_pk,
        master_audio_path=audio,
        format="WAV",
        duration_sec=1468.7147,
        sample_rate=48_000,
        channels=1,
        file_size=audio.stat().st_size,
        sha256="a" * 64,
        quality_status="PASS",
    )
    service = ReviewConsoleService(
        app_config=config,
        course_configs=(_course(),),
        repository=repo,
    )
    source = service.lecture_audio_source(lecture.lecture_id)
    assert source is not None
    assert Path(source.audio_path).resolve() == audio.resolve()
    assert source.duration_sec == pytest.approx(1468.7147)


def test_stage1221_service_reads_pipeline_history_without_mutation(tmp_path: Path):
    config, repo = _repo(tmp_path)
    lecture, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1,
        lecture_date=date(2026, 9, 10), create_pipeline_job=False,
    )
    run = repo.create_pipeline_run(
        lecture_pk=lecture.lecture_pk,
        contract_version="test",
        mode="STANDARD",
        vault_path=tmp_path / "vault",
        lecture_notes_dir="LectureVault",
        concepts_dir="LectureVault/Concepts",
    )
    repo.initialize_pipeline_steps(run.pipeline_run_pk, PIPELINE_STEPS)
    before = repo.list_pipeline_step_runs(run.pipeline_run_pk)
    service = ReviewConsoleService(
        app_config=config,
        course_configs=(_course(),),
        repository=repo,
    )
    lectures = service.list_lectures()
    snapshots = service.pipeline_runs(lecture.lecture_id)
    after = repo.list_pipeline_step_runs(run.pipeline_run_pk)
    assert lectures[0].lecture_id == lecture.lecture_id
    assert len(snapshots) == 1
    assert snapshots[0].run.pipeline_run_pk == run.pipeline_run_pk
    assert len(snapshots[0].steps) == len(PIPELINE_STEPS)
    assert before == after


def test_stage1221_cli_exposes_review_console_without_changing_recorder_gui_command():
    parser = build_parser()
    review = parser.parse_args(["review-console", "--lecture-id", "TSDA-2026F-20260910-L01"])
    recorder = parser.parse_args(["gui"])
    assert review.command == "review-console"
    assert review.lecture_id == "TSDA-2026F-20260910-L01"
    assert recorder.command == "gui"
    assert review.func is not recorder.func


def test_stage1221_qt_review_console_offscreen_has_pipeline_and_review_foundation(monkeypatch, tmp_path: Path):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from lecturevault.review_console.window import ReviewConsoleWindow

    audio = tmp_path / "master.wav"
    with wave.open(str(audio), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8_000)
        handle.writeframes(b"\x00\x00" * 8_000)

    class FakeService:
        def __init__(self):
            self.mutations = 0

        def list_lectures(self):
            return (
                LectureListItem(
                    lecture_id="TSDA-2026F-20260910-L01",
                    lecture_pk="lecture_1",
                    course_code="TSDA",
                    term="2026F",
                    lecture_date="2026-09-10",
                    lecture_sequence=1,
                    status="AUDIO_VALIDATED",
                    has_recording=True,
                ),
            )

        def lecture_audio_source(self, lecture_id):
            return LectureAudioSource(audio_path=str(audio), duration_sec=1.0)

        def pipeline_runs(self, lecture_id):
            return ()

        def pipeline_snapshot(self, lecture_id, pipeline_run_pk=None):
            return None

        def ambiguity_queue(self, lecture_id):
            return ()

        def start_pipeline(self, lecture_id):
            self.mutations += 1
            raise AssertionError("opening UI must not start pipeline")

        def resume_pipeline(self, lecture_id, pipeline_run_pk):
            self.mutations += 1
            raise AssertionError("opening UI must not resume pipeline")

    app = QApplication.instance() or QApplication([])
    service = FakeService()
    window = ReviewConsoleWindow(service=service, initial_lecture_id="TSDA-2026F-20260910-L01")
    try:
        assert window.windowTitle() == "LectureVault Review Console"
        assert window.pipeline_table.rowCount() == len(PIPELINE_STEPS)
        assert window.lecture_combo.currentData() == "TSDA-2026F-20260910-L01"
        assert window.tabs.count() == 4
        assert "source=AUDIO_VALIDATED" in window.lecture_combo.currentText()
        assert window.audio_player.loaded_path == audio.resolve()
        assert window.audio_player.time_label.text().endswith("/ 00:00:01")
        assert window.audio_player.play_button.isEnabled()
        assert service.mutations == 0
    finally:
        window.close()
        app.processEvents()


def test_stage1221_transcript_review_maps_segment_audio_and_preserves_raw(tmp_path: Path):
    config, repo = _repo(tmp_path)
    lecture, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=1,
        lecture_date=date(2026, 9, 10), create_pipeline_job=False,
    )
    audio = tmp_path / "master.wav"
    audio.write_bytes(b"RIFFfake")
    repo.register_finalized_recording(
        lecture_pk=lecture.lecture_pk,
        master_audio_path=audio,
        format="WAV",
        duration_sec=30.0,
        sample_rate=48_000,
        channels=1,
        file_size=audio.stat().st_size,
        sha256="a" * 64,
        quality_status="PASS",
    )
    segments = repo.replace_transcript_segments(
        lecture_pk=lecture.lecture_pk,
        transcript_level="RAW",
        segments=[{
            "segment_id": "C0001",
            "start_sec": 5.0,
            "end_sec": 15.0,
            "text": "We discuss time siries decomposition.",
            "language": "en",
        }],
    )
    segment = segments[0]
    raw = "time siries"
    start = segment.text.index(raw)
    ambiguity = repo.create_transcript_ambiguity(
        lecture_pk=lecture.lecture_pk,
        segment_pk=segment.segment_pk,
        raw_start_char=start,
        raw_end_char=start + len(raw),
        raw_text=raw,
        ambiguity_type="TECHNICAL_TERM",
        detection_method="DETERMINISTIC_FUZZY_TECHNICAL_TERM",
        detector_version=config.ambiguity_detection.detector_version,
        detection_score=0.95,
    )
    candidate = repo.create_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_text="time series",
        candidate_source="PRIMARY_RESOURCE",
        generator_version="test",
        rank=1,
        lexical_score=0.9,
        final_score=0.95,
        eligible_for_auto_resolution=True,
    )
    before = tuple(repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW"))
    service = ReviewConsoleService(
        app_config=config,
        course_configs=(_course(),),
        repository=repo,
    )
    queue = service.ambiguity_queue(lecture.lecture_id)
    assert len(queue) == 1
    assert queue[0].start_sec == 5.0
    assert queue[0].end_sec == 15.0
    assert Path(queue[0].audio_path).resolve() == audio.resolve()
    service.accept_ambiguity_candidate(
        ambiguity_pk=ambiguity.ambiguity_pk,
        candidate_pk=candidate.candidate_pk,
    )
    after = tuple(repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW"))
    assert before == after
    assert service.ambiguity_queue(lecture.lecture_id) == ()
