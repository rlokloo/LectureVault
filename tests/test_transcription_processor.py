from __future__ import annotations

from datetime import date
import math
from pathlib import Path
import wave

import numpy as np
import pytest

from lecturevault.audio.processor import AudioProcessor
from lecturevault.audio.validator import sha256_file
from lecturevault.config import (
    AppConfig,
    AppPaths,
    AudioProcessingConfig,
    CourseConfig,
    LoggingConfig,
    TranscriptionConfig,
    ensure_runtime_directories,
)
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.db.schema import initialize_database
from lecturevault.pipeline.states import JobState
from lecturevault.stt.base import STTRequest, STTResponse, TimedTextSegment
from lecturevault.stt.processor import TranscriptionError, TranscriptionProcessor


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
        primary_language="en",
        expected_languages=("en", "ko"),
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
        audio_processing=AudioProcessingConfig(
            chunk_target_sec=3.0,
            chunk_overlap_sec=1.0,
            min_total_speech_ratio=0.001,
        ),
        transcription=TranscriptionConfig(
            price_per_audio_minute_usd=0.0045,
            pricing_version="test-price",
        ),
    )
    ensure_runtime_directories(app, [_course()])
    initialize_database(paths.db_path)
    return app


def _write_audio(path: Path, sample_rate: int = 48000) -> None:
    t = np.arange(sample_rate * 6, dtype=np.float64) / sample_rate
    signal = (0.20 * 32767 * np.sin(2 * math.pi * 330 * t)).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(signal.tobytes())


class FakeBackend:
    provider = "fake"
    model = "fake-transcribe"

    def __init__(self, responses: list[STTResponse], fail_on_call: int | None = None):
        self.responses = list(responses)
        self.calls: list[STTRequest] = []
        self.fail_on_call = fail_on_call

    def transcribe(self, request: STTRequest) -> STTResponse:
        self.calls.append(request)
        if self.fail_on_call is not None and len(self.calls) == self.fail_on_call:
            raise RuntimeError("synthetic backend failure")
        return self.responses[len(self.calls) - 1]


def _prepare(tmp_path: Path):
    app = _app(tmp_path)
    repo = LectureVaultRepository(app.paths.db_path)
    repo.ensure_course(_course())
    lecture, job = repo.create_lecture(
        course_code="TSDA",
        term="2026F",
        lecture_sequence=1,
        lecture_date=date(2026, 9, 9),
    )
    audio = tmp_path / "master.wav"
    _write_audio(audio)
    repo.register_finalized_recording(
        lecture_pk=lecture.lecture_pk,
        master_audio_path=audio,
        format="WAV/PCM16",
        duration_sec=6.0,
        sample_rate=48000,
        channels=1,
        file_size=audio.stat().st_size,
        sha256=sha256_file(audio),
        quality_status="NOT_EVALUATED",
    )
    repo.transition_job(job.job_pk, JobState.RECORDING, reason="test")
    repo.transition_job(job.job_pk, JobState.RECORDED, reason="test")
    stage3 = AudioProcessor(app_config=app, repository=repo).process(lecture_id=lecture.lecture_id)
    assert stage3.job.state == JobState.AUDIO_VALIDATED
    return app, repo, lecture


def test_transcription_processor_writes_raw_artifacts_languages_cost_and_reuses(tmp_path):
    app, repo, lecture = _prepare(tmp_path)
    # 6 seconds with 3s chunks / 1s overlap -> three chunks.
    responses = [
        STTResponse(
            "Today we discuss weak stationarity and autocorrelation.",
            ("en",),
            (TimedTextSegment(0.1, 2.2, "Today we discuss weak stationarity and autocorrelation."),),
        ),
        STTResponse(
            "이제 stationarity 조건을 한국어로 설명하겠습니다.",
            ("ko", "en"),
            (TimedTextSegment(0.0, 2.0, "이제 stationarity 조건을 한국어로 설명하겠습니다."),),
        ),
        STTResponse(
            "The ARIMA model will be introduced next.",
            ("en",),
            (TimedTextSegment(0.2, 1.9, "The ARIMA model will be introduced next."),),
        ),
    ]
    backend = FakeBackend(responses)
    processor = TranscriptionProcessor(
        app_config=app,
        repository=repo,
        backend=backend,
        course_configs=[_course()],
    )
    result = processor.process(lecture_id=lecture.lecture_id, keywords=["ARIMA"])

    assert result.job.state == JobState.TRANSCRIBED
    assert result.chunk_count == 3
    assert result.api_chunk_count == 3
    assert result.cached_chunk_count == 0
    assert result.language_summary["overall"] == "mixed"
    assert Path(result.json_path).exists()
    assert Path(result.text_path).exists()
    assert len(repo.list_transcript_segments(lecture_pk=lecture.lecture_pk, transcript_level="RAW")) == 3
    assert result.estimated_cost_usd > 0
    assert all(call.language_hints == ("en", "ko") for call in backend.calls)
    assert all("ARIMA" in call.keywords for call in backend.calls)

    reused = processor.process(lecture_id=lecture.lecture_id, keywords=["ARIMA"])
    assert reused.reused is True
    assert reused.job.state == JobState.TRANSCRIBED
    assert len(backend.calls) == 3  # no additional API calls


def test_failed_stt_retry_reuses_completed_chunk_cache(tmp_path):
    app, repo, lecture = _prepare(tmp_path)
    first_backend = FakeBackend(
        [
            STTResponse("first chunk text", ("en",)),
            STTResponse("second chunk text", ("en",)),
            STTResponse("third chunk text", ("en",)),
        ],
        fail_on_call=2,
    )
    processor = TranscriptionProcessor(
        app_config=app,
        repository=repo,
        backend=first_backend,
        course_configs=[_course()],
    )
    with pytest.raises(TranscriptionError):
        processor.process(lecture_id=lecture.lecture_id)
    job = repo.get_pipeline_job_for_lecture(lecture.lecture_pk)
    assert job is not None and job.state == JobState.FAILED_STT
    assert len(first_backend.calls) == 2

    # The first chunk is persisted. Retry should call the backend only for chunks 2 and 3.
    retry_backend = FakeBackend(
        [STTResponse("second chunk text", ("en",)), STTResponse("third chunk text", ("en",))]
    )
    retry_processor = TranscriptionProcessor(
        app_config=app,
        repository=repo,
        backend=retry_backend,
        course_configs=[_course()],
    )
    result = retry_processor.process(lecture_id=lecture.lecture_id, retry=True)
    assert result.job.state == JobState.TRANSCRIBED
    assert result.cached_chunk_count == 1
    assert result.api_chunk_count == 2
    assert len(retry_backend.calls) == 2
