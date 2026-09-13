from __future__ import annotations

from datetime import date
import math
from pathlib import Path
import wave

import numpy as np

from lecturevault.audio.processor import AudioProcessor
from lecturevault.audio.validator import sha256_file
from lecturevault.config import AppConfig, AppPaths, CourseConfig, LoggingConfig
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.pipeline.states import JobState


def _write_test_audio(path: Path, sample_rate: int = 48000) -> None:
    silence = np.zeros(sample_rate // 2, dtype="<i2")
    t = np.arange(sample_rate * 4, dtype=np.float64) / sample_rate
    tone = (0.2 * 32767 * np.sin(2 * math.pi * 330 * t)).astype("<i2")
    data = np.concatenate([silence, tone, silence])
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(data.tobytes())


def test_audio_processor_transitions_and_is_idempotent(tmp_path):
    paths = AppPaths(
        project_root=tmp_path,
        data_dir=tmp_path / "data",
        courses_dir=tmp_path / "courses",
        logs_dir=tmp_path / "logs",
        db_path=tmp_path / "data" / "lecturevault.sqlite3",
    )
    paths.data_dir.mkdir(parents=True)
    app_config = AppConfig(
        name="LectureVault",
        environment="test",
        paths=paths,
        logging=LoggingConfig(),
    )
    initialize_database(paths.db_path)
    repo = LectureVaultRepository(paths.db_path)
    repo.ensure_course(
        CourseConfig(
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
    )
    lecture, job = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=1,
        lecture_date=date(2026, 9, 9),
    )
    audio = tmp_path / "master.wav"
    _write_test_audio(audio)
    with wave.open(str(audio), "rb") as wav:
        duration = wav.getnframes() / wav.getframerate()
    repo.register_finalized_recording(
        lecture_pk=lecture.lecture_pk,
        master_audio_path=audio,
        format="WAV/PCM16",
        duration_sec=duration,
        sample_rate=48000,
        channels=1,
        file_size=audio.stat().st_size,
        sha256=sha256_file(audio),
        quality_status="NOT_EVALUATED",
    )
    repo.transition_job(job.job_pk, JobState.RECORDING, reason="test")
    repo.transition_job(job.job_pk, JobState.RECORDED, reason="test")

    processor = AudioProcessor(app_config=app_config, repository=repo)
    result = processor.process(lecture_id=lecture.lecture_id)
    assert result.job.state == JobState.AUDIO_VALIDATED
    assert result.vad.intervals
    assert result.chunks.chunks
    assert Path(result.manifest_path).exists()
    assert all(Path(chunk.file_path).exists() for chunk in result.chunks.chunks)

    reused = processor.process(lecture_id=lecture.lecture_id)
    assert reused.reused is True
    assert reused.job.state == JobState.AUDIO_VALIDATED
