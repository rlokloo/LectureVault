from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json

from lecturevault import __version__
from lecturevault.config import AppConfig
from lecturevault.db.models import Artifact, Job
from lecturevault.db.repository import LectureVaultRepository, utc_now_iso
from lecturevault.pipeline.states import JobState

from .chunker import ChunkPlan, build_chunk_plan, materialize_chunk_plan
from .quality import AudioQualityResult, analyze_wav_quality
from .validator import AudioValidationResult, sha256_file, validate_master_wav
from .vad import VadResult, detect_speech_energy


class AudioProcessingError(RuntimeError):
    """Raised when Stage 3 cannot safely validate/process master audio."""


@dataclass(frozen=True)
class AudioProcessingResult:
    lecture_id: str
    job: Job
    manifest_path: str
    artifact: Artifact | None
    validation: AudioValidationResult
    quality: AudioQualityResult
    vad: VadResult
    chunks: ChunkPlan
    reused: bool = False


class AudioProcessor:
    MANIFEST_ARTIFACT_TYPE = "AUDIO_PROCESSING_MANIFEST"
    MANIFEST_SCHEMA_VERSION = "1.0"

    def __init__(
        self,
        *,
        app_config: AppConfig,
        repository: LectureVaultRepository,
    ) -> None:
        self.app_config = app_config
        self.repository = repository

    def _processing_root(self, lecture_id: str) -> Path:
        return self.app_config.paths.data_dir / "audio" / "processing" / lecture_id

    def _manifest_path(self, lecture_id: str) -> Path:
        return self._processing_root(lecture_id) / "audio_processing_manifest.json"

    def _load_existing(self, lecture_id: str):
        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        job = self.repository.get_pipeline_job_for_lecture(lecture.lecture_pk)
        artifact = self.repository.get_latest_artifact(
            lecture_pk=lecture.lecture_pk,
            artifact_type=self.MANIFEST_ARTIFACT_TYPE,
        )
        if not job or job.state != JobState.AUDIO_VALIDATED or artifact is None:
            return None
        path = Path(artifact.file_path)
        if not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        # For user-facing idempotency we only need the manifest to be present and input hash stable.
        recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
        if recording is None or payload.get("master_audio", {}).get("sha256") != recording.sha256:
            return None
        return payload, job, artifact

    def process(
        self,
        *,
        lecture_id: str,
        retry: bool = False,
        materialize_chunks: bool = True,
    ) -> AudioProcessingResult:
        existing = self._load_existing(lecture_id)
        if existing is not None:
            payload, job, artifact = existing
            return self._result_from_payload(payload, job=job, artifact=artifact, reused=True)

        lecture = self.repository.get_lecture(lecture_id)
        if lecture is None:
            raise KeyError(f"Lecture not found: {lecture_id}")
        job = self.repository.get_pipeline_job_for_lecture(lecture.lecture_pk)
        recording = self.repository.get_recording_for_lecture(lecture.lecture_pk)
        if job is None:
            raise AudioProcessingError(f"Lecture has no pipeline job: {lecture_id}")
        if recording is None:
            raise AudioProcessingError(f"Lecture has no finalized master recording: {lecture_id}")

        if job.state == JobState.RECORDED:
            job = self.repository.transition_job(
                job.job_pk,
                JobState.AUDIO_VALIDATING,
                reason="stage3_audio_processing_started",
            )
        elif job.state == JobState.FAILED_AUDIO and retry:
            job = self.repository.retry_job(
                job.job_pk,
                JobState.AUDIO_VALIDATING,
                reason="stage3_audio_processing_retry",
            )
        else:
            raise AudioProcessingError(
                f"Audio processing requires RECORDED or retryable FAILED_AUDIO state; got {job.state}."
            )

        try:
            validation = validate_master_wav(
                recording.master_audio_path,
                expected_sha256=recording.sha256,
                expected_sample_rate=recording.sample_rate,
                expected_channels=recording.channels,
                expected_duration_sec=recording.duration_sec,
            )
            if not validation.valid:
                self.repository.update_recording_quality_status(
                    lecture_pk=lecture.lecture_pk,
                    quality_status="INVALID",
                )
                raise AudioProcessingError("Audio validation failed: " + "; ".join(validation.errors))

            quality = analyze_wav_quality(
                recording.master_audio_path,
                window_ms=self.app_config.audio_processing.quality_window_ms,
                near_silence_dbfs=self.app_config.audio_processing.near_silence_dbfs,
                low_level_warning_dbfs=self.app_config.audio_processing.low_level_warning_dbfs,
                clipping_warning_ratio=self.app_config.audio_processing.clipping_warning_ratio,
            )
            self.repository.update_recording_quality_status(
                lecture_pk=lecture.lecture_pk,
                quality_status=quality.status,
            )
            if quality.status == "FAIL":
                raise AudioProcessingError("Audio quality gate failed: " + "; ".join(quality.warnings))

            vad = detect_speech_energy(
                recording.master_audio_path,
                frame_ms=self.app_config.audio_processing.vad_frame_ms,
                min_speech_ms=self.app_config.audio_processing.vad_min_speech_ms,
                bridge_silence_ms=self.app_config.audio_processing.vad_bridge_silence_ms,
                padding_ms=self.app_config.audio_processing.vad_padding_ms,
            )
            if not vad.intervals or vad.speech_ratio < self.app_config.audio_processing.min_total_speech_ratio:
                self.repository.update_recording_quality_status(
                    lecture_pk=lecture.lecture_pk,
                    quality_status="FAIL_NO_SPEECH",
                )
                raise AudioProcessingError(
                    f"No usable speech detected (speech_ratio={vad.speech_ratio:.6f})."
                )

            plan = build_chunk_plan(
                duration_sec=validation.duration_sec,
                sample_rate=validation.sample_rate,
                channels=validation.channels,
                sample_width_bytes=validation.sample_width_bytes,
                speech_intervals=vad.intervals,
                target_duration_sec=self.app_config.audio_processing.chunk_target_sec,
                overlap_sec=self.app_config.audio_processing.chunk_overlap_sec,
                max_chunk_bytes=self.app_config.audio_processing.max_chunk_bytes,
                min_speech_ratio=self.app_config.audio_processing.min_chunk_speech_ratio,
            )
            if not plan.chunks:
                raise AudioProcessingError("VAD found speech but chunk planner produced no usable chunks.")

            root = self._processing_root(lecture_id)
            root.mkdir(parents=True, exist_ok=True)
            if materialize_chunks:
                plan = materialize_chunk_plan(
                    recording.master_audio_path,
                    plan,
                    output_dir=root / "chunks",
                )

            payload = {
                "schema_version": self.MANIFEST_SCHEMA_VERSION,
                "generated_at": utc_now_iso(),
                "producer": "lecturevault.audio.processor",
                "producer_version": __version__,
                "lecture_id": lecture_id,
                "master_audio": {
                    "path": str(Path(recording.master_audio_path).resolve()),
                    "sha256": recording.sha256,
                    "duration_sec": recording.duration_sec,
                    "sample_rate": recording.sample_rate,
                    "channels": recording.channels,
                    "format": recording.format,
                },
                "validation": validation.to_dict(),
                "quality": quality.to_dict(),
                "vad": vad.to_dict(),
                "chunks": plan.to_dict(),
            }
            manifest_path = self._manifest_path(lecture_id)
            self._atomic_write_json(manifest_path, payload)
            manifest_sha = sha256_file(manifest_path)
            artifact = self.repository.create_artifact(
                lecture_pk=lecture.lecture_pk,
                artifact_type=self.MANIFEST_ARTIFACT_TYPE,
                file_path=manifest_path,
                schema_version=self.MANIFEST_SCHEMA_VERSION,
                sha256=manifest_sha,
                producer="lecturevault.audio.processor",
                producer_version=__version__,
            )
            job = self.repository.transition_job(
                job.job_pk,
                JobState.AUDIO_VALIDATED,
                reason="stage3_audio_processing_completed",
            )
            return AudioProcessingResult(
                lecture_id=lecture_id,
                job=job,
                manifest_path=str(manifest_path.resolve()),
                artifact=artifact,
                validation=validation,
                quality=quality,
                vad=vad,
                chunks=plan,
            )
        except Exception as exc:
            current = self.repository.get_job(job.job_pk)
            if current is not None and current.state == JobState.AUDIO_VALIDATING:
                self.repository.transition_job(
                    job.job_pk,
                    JobState.FAILED_AUDIO,
                    reason="stage3_audio_processing_failed",
                    error_code="AUDIO_PROCESSING_FAILED",
                    error_message=str(exc),
                )
            if isinstance(exc, AudioProcessingError):
                raise
            raise AudioProcessingError(str(exc)) from exc

    @staticmethod
    def _atomic_write_json(path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)

    def _result_from_payload(self, payload: dict, *, job: Job, artifact: Artifact, reused: bool) -> AudioProcessingResult:
        validation_data = payload["validation"]
        validation = AudioValidationResult(
            valid=bool(validation_data["valid"]),
            errors=tuple(validation_data.get("errors", [])),
            warnings=tuple(validation_data.get("warnings", [])),
            file_path=validation_data["file_path"],
            file_size=int(validation_data["file_size"]),
            sha256=validation_data["sha256"],
            format=validation_data["format"],
            sample_rate=int(validation_data["sample_rate"]),
            channels=int(validation_data["channels"]),
            sample_width_bytes=int(validation_data["sample_width_bytes"]),
            frame_count=int(validation_data["frame_count"]),
            duration_sec=float(validation_data["duration_sec"]),
            compression_type=validation_data["compression_type"],
        )
        quality_data = payload["quality"]
        quality = AudioQualityResult(
            status=quality_data["status"],
            warnings=tuple(quality_data.get("warnings", [])),
            overall_rms_dbfs=float(quality_data["overall_rms_dbfs"]),
            peak_dbfs=float(quality_data["peak_dbfs"]),
            clipping_ratio=float(quality_data["clipping_ratio"]),
            near_silence_ratio=float(quality_data["near_silence_ratio"]),
            dc_offset_abs=float(quality_data["dc_offset_abs"]),
            noise_floor_proxy_dbfs=float(quality_data["noise_floor_proxy_dbfs"]),
            speech_level_proxy_dbfs=float(quality_data["speech_level_proxy_dbfs"]),
            dynamic_range_proxy_db=float(quality_data["dynamic_range_proxy_db"]),
            analysis_window_ms=int(quality_data["analysis_window_ms"]),
        )
        vad_data = payload["vad"]
        from .vad import SpeechInterval
        vad = VadResult(
            method=vad_data["method"],
            frame_ms=int(vad_data["frame_ms"]),
            threshold_dbfs=float(vad_data["threshold_dbfs"]),
            noise_floor_proxy_dbfs=float(vad_data["noise_floor_proxy_dbfs"]),
            speech_ratio=float(vad_data["speech_ratio"]),
            intervals=tuple(
                SpeechInterval(float(item["start_sec"]), float(item["end_sec"]))
                for item in vad_data.get("intervals", [])
            ),
        )
        chunk_data = payload["chunks"]
        from .chunker import AudioChunk
        chunks = ChunkPlan(
            target_duration_sec=float(chunk_data["target_duration_sec"]),
            effective_duration_sec=float(chunk_data["effective_duration_sec"]),
            overlap_sec=float(chunk_data["overlap_sec"]),
            max_chunk_bytes=int(chunk_data["max_chunk_bytes"]),
            chunks=tuple(AudioChunk(**item) for item in chunk_data.get("chunks", [])),
        )
        return AudioProcessingResult(
            lecture_id=payload["lecture_id"],
            job=job,
            manifest_path=artifact.file_path,
            artifact=artifact,
            validation=validation,
            quality=quality,
            vad=vad,
            chunks=chunks,
            reused=reused,
        )
