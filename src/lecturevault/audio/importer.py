from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
import json
import shutil
import subprocess
import uuid

from lecturevault import __version__
from lecturevault.config import AppConfig
from lecturevault.db.models import Artifact, Job, Lecture, Recording, RecordingSource
from lecturevault.db.repository import LectureVaultRepository, utc_now_iso
from lecturevault.pipeline.states import JobState

from .processor import AudioProcessingResult, AudioProcessor
from .validator import AudioValidationResult, sha256_file, validate_master_wav


SUPPORTED_EXTERNAL_AUDIO_EXTENSIONS = {
    ".wav",
    ".m4a",
    ".mp3",
    ".aac",
    ".flac",
    ".mp4",
}


class AudioImportError(RuntimeError):
    """Raised when an external recording cannot be safely imported."""


class DuplicateAudioImportError(AudioImportError):
    """Raised when the exact source bytes were imported previously."""


@dataclass(frozen=True)
class CanonicalizedAudio:
    file_path: str
    validation: AudioValidationResult
    converter: str
    converter_version: str | None


@dataclass(frozen=True)
class ExternalAudioImportResult:
    lecture: Lecture
    job: Job
    recording: Recording
    recording_source: RecordingSource
    source_artifact: Artifact
    import_manifest_artifact: Artifact
    source_copy_path: str
    master_audio_path: str
    source_sha256: str
    source_format: str
    audio_processing: AudioProcessingResult | None = None
    processing_error: str | None = None


class FfmpegCanonicalizer:
    """Decode arbitrary supported audio into LectureVault's canonical master WAV."""

    def __init__(self, executable: str | Path | None = None) -> None:
        if executable is None:
            try:
                import imageio_ffmpeg
            except ImportError as exc:  # pragma: no cover - dependency/runtime guard
                raise AudioImportError(
                    "imageio-ffmpeg is required for external audio import. "
                    "Run `pip install -e \".[dev]\"`."
                ) from exc
            executable = imageio_ffmpeg.get_ffmpeg_exe()
            self.converter_version = getattr(imageio_ffmpeg, "__version__", None)
        else:
            self.converter_version = None
        self.executable = str(executable)

    def convert(
        self,
        source_path: str | Path,
        output_path: str | Path,
        *,
        sample_rate: int = 48_000,
    ) -> CanonicalizedAudio:
        source = Path(source_path).resolve()
        output = Path(output_path).resolve()
        output.parent.mkdir(parents=True, exist_ok=True)

        command = [
            self.executable,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-y",
            "-i",
            str(source),
            "-map",
            "0:a:0",
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-c:a",
            "pcm_s16le",
            str(output),
        ]
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "unknown ffmpeg error").strip()
            raise AudioImportError(f"FFmpeg could not decode the source audio: {detail}")

        validation = validate_master_wav(
            output,
            expected_sample_rate=sample_rate,
            expected_channels=1,
        )
        if not validation.valid:
            raise AudioImportError(
                "Canonical WAV validation failed: " + "; ".join(validation.errors)
            )
        return CanonicalizedAudio(
            file_path=str(output),
            validation=validation,
            converter="ffmpeg",
            converter_version=self.converter_version,
        )


class ExternalAudioImporter:
    IMPORT_MANIFEST_ARTIFACT_TYPE = "AUDIO_IMPORT_MANIFEST"
    IMPORT_MANIFEST_SCHEMA_VERSION = "1.0"

    def __init__(
        self,
        *,
        app_config: AppConfig,
        repository: LectureVaultRepository,
        audio_processor: AudioProcessor | None = None,
        canonicalizer: FfmpegCanonicalizer | None = None,
    ) -> None:
        self.app_config = app_config
        self.repository = repository
        self.audio_processor = audio_processor
        self.canonicalizer = canonicalizer or FfmpegCanonicalizer()

    def import_audio(
        self,
        *,
        source_path: str | Path,
        course_code: str,
        term: str,
        lecture_sequence: int,
        lecture_date: date,
        process_audio: bool = True,
    ) -> ExternalAudioImportResult:
        source = Path(source_path).expanduser().resolve()
        self._validate_source(source)
        source_sha256 = sha256_file(source)

        duplicate = self.repository.find_recording_source_by_hash(source_sha256)
        if duplicate is not None:
            existing = self.repository.get_lecture_by_pk(duplicate.lecture_pk)
            suffix = f" ({existing.lecture_id})" if existing else ""
            raise DuplicateAudioImportError(
                "This exact recording has already been imported" + suffix + "."
            )

        temp_root = self.app_config.paths.data_dir / "audio" / "import_temp"
        temp_root.mkdir(parents=True, exist_ok=True)
        temp_wav = temp_root / f"{source_sha256[:16]}_{uuid.uuid4().hex}.part.wav"
        canonical: CanonicalizedAudio | None = None
        lecture: Lecture | None = None
        source_copy: Path | None = None
        master_path: Path | None = None
        import_committed = False

        try:
            # Decode/validate before creating a lecture row so malformed files do not consume
            # lecture sequence numbers or leave failed placeholder lectures behind.
            canonical = self.canonicalizer.convert(source, temp_wav, sample_rate=48_000)

            lecture, job = self.repository.create_lecture(
                course_code=course_code,
                term=term,
                lecture_sequence=lecture_sequence,
                lecture_date=lecture_date,
            )
            if job is None:
                raise AudioImportError("Lecture pipeline job was not created.")

            source_dir = self.app_config.paths.data_dir / "audio" / "source" / lecture.lecture_id
            source_dir.mkdir(parents=True, exist_ok=True)
            source_copy = source_dir / f"original{source.suffix.lower()}"
            self._atomic_copy(source, source_copy)

            master_dir = self.app_config.paths.data_dir / "audio" / "master"
            master_dir.mkdir(parents=True, exist_ok=True)
            master_path = master_dir / f"{lecture.lecture_id}.wav"
            if master_path.exists():
                raise AudioImportError(f"Canonical master already exists: {master_path}")
            Path(canonical.file_path).replace(master_path)

            master_validation = validate_master_wav(
                master_path,
                expected_sample_rate=48_000,
                expected_channels=1,
            )
            if not master_validation.valid:
                raise AudioImportError(
                    "Final master WAV validation failed: "
                    + "; ".join(master_validation.errors)
                )

            job = self.repository.transition_job(
                job.job_pk,
                JobState.RECORDING,
                reason="external_audio_import_started",
            )
            recording, _ = self.repository.register_finalized_recording(
                lecture_pk=lecture.lecture_pk,
                master_audio_path=master_path,
                format="WAV/PCM16",
                duration_sec=master_validation.duration_sec,
                sample_rate=master_validation.sample_rate,
                channels=master_validation.channels,
                file_size=master_validation.file_size,
                sha256=master_validation.sha256,
                quality_status="NOT_EVALUATED",
            )
            source_artifact = self.repository.create_artifact(
                lecture_pk=lecture.lecture_pk,
                artifact_type="SOURCE_AUDIO",
                file_path=source_copy,
                schema_version="1.0",
                sha256=source_sha256,
                producer="lecturevault.audio.importer",
                producer_version=__version__,
            )
            recording_source = self.repository.register_recording_source(
                recording_pk=recording.recording_pk,
                lecture_pk=lecture.lecture_pk,
                source_type="EXTERNAL_IMPORT",
                original_path=source,
                preserved_path=source_copy,
                original_name=source.name,
                original_format=source.suffix.lower().lstrip(".") or "unknown",
                original_file_size=source.stat().st_size,
                source_sha256=source_sha256,
            )
            job = self.repository.transition_job(
                job.job_pk,
                JobState.RECORDED,
                reason="external_audio_import_completed",
            )

            manifest_path = source_dir / "audio_import_manifest.json"
            payload = {
                "schema_version": self.IMPORT_MANIFEST_SCHEMA_VERSION,
                "generated_at": utc_now_iso(),
                "producer": "lecturevault.audio.importer",
                "producer_version": __version__,
                "lecture_id": lecture.lecture_id,
                "source": {
                    "source_type": recording_source.source_type,
                    "original_path": recording_source.original_path,
                    "preserved_path": recording_source.preserved_path,
                    "original_name": recording_source.original_name,
                    "original_format": recording_source.original_format,
                    "original_file_size": recording_source.original_file_size,
                    "sha256": recording_source.source_sha256,
                },
                "canonical_master": {
                    "path": str(master_path.resolve()),
                    "format": "WAV/PCM16",
                    "sample_rate": master_validation.sample_rate,
                    "channels": master_validation.channels,
                    "duration_sec": master_validation.duration_sec,
                    "file_size": master_validation.file_size,
                    "sha256": master_validation.sha256,
                },
                "converter": {
                    "name": canonical.converter,
                    "version": canonical.converter_version,
                },
            }
            self._atomic_write_json(manifest_path, payload)
            manifest_artifact = self.repository.create_artifact(
                lecture_pk=lecture.lecture_pk,
                artifact_type=self.IMPORT_MANIFEST_ARTIFACT_TYPE,
                file_path=manifest_path,
                schema_version=self.IMPORT_MANIFEST_SCHEMA_VERSION,
                sha256=sha256_file(manifest_path),
                producer="lecturevault.audio.importer",
                producer_version=__version__,
            )
            import_committed = True

            processing_result = None
            processing_error = None
            if process_audio:
                if self.audio_processor is None:
                    processing_error = "process_audio=True requires an AudioProcessor instance."
                else:
                    try:
                        processing_result = self.audio_processor.process(
                            lecture_id=lecture.lecture_id
                        )
                        job = processing_result.job
                    except Exception as exc:
                        # Import has already committed. Preserve it and surface Stage 3 as
                        # a separate retryable processing failure instead of pretending the
                        # external source import failed.
                        processing_error = str(exc)
                        current_job = self.repository.get_pipeline_job_for_lecture(lecture.lecture_pk)
                        if current_job is not None:
                            job = current_job

            return ExternalAudioImportResult(
                lecture=lecture,
                job=job,
                recording=recording,
                recording_source=recording_source,
                source_artifact=source_artifact,
                import_manifest_artifact=manifest_artifact,
                source_copy_path=str(source_copy.resolve()),
                master_audio_path=str(master_path.resolve()),
                source_sha256=source_sha256,
                source_format=recording_source.original_format,
                audio_processing=processing_result,
                processing_error=processing_error,
            )
        except Exception as exc:
            if not import_committed:
                # Roll back only artifacts created by this import. The user's original
                # source file is never modified or deleted.
                if lecture is not None:
                    self.repository.delete_lecture(lecture.lecture_pk)
                if source_copy is not None and source_copy.parent.exists():
                    shutil.rmtree(source_copy.parent, ignore_errors=True)
                if master_path is not None:
                    master_path.unlink(missing_ok=True)
            raise
        finally:
            temp_wav.unlink(missing_ok=True)

    @staticmethod
    def _validate_source(source: Path) -> None:
        if not source.exists():
            raise AudioImportError(f"Source audio does not exist: {source}")
        if not source.is_file():
            raise AudioImportError(f"Source audio is not a file: {source}")
        if source.stat().st_size <= 0:
            raise AudioImportError(f"Source audio is empty: {source}")
        if source.suffix.lower() not in SUPPORTED_EXTERNAL_AUDIO_EXTENSIONS:
            supported = ", ".join(sorted(SUPPORTED_EXTERNAL_AUDIO_EXTENSIONS))
            raise AudioImportError(
                f"Unsupported audio extension {source.suffix!r}. Supported: {supported}"
            )

    @staticmethod
    def _atomic_copy(source: Path, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp = destination.with_suffix(destination.suffix + ".part")
        if destination.exists() or temp.exists():
            raise AudioImportError(f"Import destination already exists: {destination}")
        try:
            shutil.copy2(source, temp)
            temp.replace(destination)
        finally:
            temp.unlink(missing_ok=True)

    @staticmethod
    def _atomic_write_json(path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)
