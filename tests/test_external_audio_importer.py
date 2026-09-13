from __future__ import annotations

from datetime import date
import math
from pathlib import Path
import wave
import subprocess

import imageio_ffmpeg

import numpy as np
import pytest

from lecturevault.audio.importer import DuplicateAudioImportError, ExternalAudioImporter
from lecturevault.audio.processor import AudioProcessor
from lecturevault.audio.validator import sha256_file
from lecturevault.config import AppConfig, AppPaths, CourseConfig, LoggingConfig, ensure_runtime_directories
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.pipeline.states import JobState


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
    )


def _app(tmp_path: Path) -> AppConfig:
    paths = AppPaths(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        courses_dir=tmp_path / "courses",
        logs_dir=tmp_path / "logs",
        db_path=tmp_path / "data" / "lecturevault.sqlite3",
    )
    app = AppConfig(
        name="LectureVault",
        environment="test",
        paths=paths,
        logging=LoggingConfig(),
    )
    ensure_runtime_directories(app, [_course()])
    initialize_database(paths.db_path)
    return app


def _write_stereo_44100(path: Path) -> None:
    sample_rate = 44_100
    silence = np.zeros((sample_rate // 2, 2), dtype="<i2")
    t = np.arange(sample_rate * 3, dtype=np.float64) / sample_rate
    left = (0.18 * 32767 * np.sin(2 * math.pi * 330 * t)).astype("<i2")
    right = (0.16 * 32767 * np.sin(2 * math.pi * 440 * t)).astype("<i2")
    tone = np.column_stack([left, right]).astype("<i2")
    data = np.vstack([silence, tone, silence])
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(data.tobytes())


def test_external_audio_import_preserves_source_normalizes_and_runs_stage3(tmp_path):
    app = _app(tmp_path)
    repo = LectureVaultRepository(app.paths.db_path)
    repo.ensure_course(_course())
    source = tmp_path / "old_windows_recording.wav"
    _write_stereo_44100(source)
    original_hash = sha256_file(source)

    processor = AudioProcessor(app_config=app, repository=repo)
    importer = ExternalAudioImporter(
        app_config=app,
        repository=repo,
        audio_processor=processor,
    )
    result = importer.import_audio(
        source_path=source,
        course_code="TSDA",
        term="2026F",
        lecture_sequence=1,
        lecture_date=date(2026, 9, 3),
        process_audio=True,
    )

    assert result.lecture.lecture_id == "TSDA-2026F-20260903-L01"
    assert result.job.state == JobState.AUDIO_VALIDATED
    assert result.processing_error is None
    assert Path(result.source_copy_path).exists()
    assert sha256_file(result.source_copy_path) == original_hash
    assert sha256_file(source) == original_hash  # user-owned original is untouched

    with wave.open(result.master_audio_path, "rb") as wav:
        assert wav.getframerate() == 48_000
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2

    source_row = repo.get_recording_source_for_lecture(result.lecture.lecture_pk)
    assert source_row is not None
    assert source_row.source_type == "EXTERNAL_IMPORT"
    assert source_row.original_format == "wav"
    assert source_row.source_sha256 == original_hash

    assert (app.paths.data_dir / "audio" / "source" / result.lecture.lecture_id / "audio_import_manifest.json").exists()
    assert result.audio_processing is not None
    assert result.audio_processing.chunks.chunks


def test_external_audio_import_rejects_duplicate_source_hash(tmp_path):
    app = _app(tmp_path)
    repo = LectureVaultRepository(app.paths.db_path)
    repo.ensure_course(_course())
    source = tmp_path / "same.wav"
    _write_stereo_44100(source)
    importer = ExternalAudioImporter(
        app_config=app,
        repository=repo,
        audio_processor=AudioProcessor(app_config=app, repository=repo),
    )

    importer.import_audio(
        source_path=source,
        course_code="TSDA",
        term="2026F",
        lecture_sequence=1,
        lecture_date=date(2026, 9, 3),
        process_audio=False,
    )

    with pytest.raises(DuplicateAudioImportError, match="already been imported"):
        importer.import_audio(
            source_path=source,
            course_code="TSDA",
            term="2026F",
            lecture_sequence=2,
            lecture_date=date(2026, 9, 5),
            process_audio=False,
        )

    assert repo.next_lecture_sequence("TSDA", "2026F") == 2


def test_external_audio_import_accepts_m4a_windows_recorder_style_input(tmp_path):
    app = _app(tmp_path)
    repo = LectureVaultRepository(app.paths.db_path)
    repo.ensure_course(_course())

    source_wav = tmp_path / "source.wav"
    _write_stereo_44100(source_wav)
    source_m4a = tmp_path / "windows_recorder_sample.m4a"
    command = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source_wav),
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        str(source_m4a),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    assert completed.returncode == 0, completed.stderr

    importer = ExternalAudioImporter(
        app_config=app,
        repository=repo,
        audio_processor=AudioProcessor(app_config=app, repository=repo),
    )
    result = importer.import_audio(
        source_path=source_m4a,
        course_code="TSDA",
        term="2026F",
        lecture_sequence=1,
        lecture_date=date(2026, 9, 3),
        process_audio=False,
    )

    assert result.source_format == "m4a"
    assert result.job.state == JobState.RECORDED
    assert Path(result.source_copy_path).suffix == ".m4a"
    with wave.open(result.master_audio_path, "rb") as wav:
        assert wav.getframerate() == 48_000
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
