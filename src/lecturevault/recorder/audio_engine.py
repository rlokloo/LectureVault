from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import hashlib
import os
from pathlib import Path
import queue
import threading
import wave
from typing import Any, Callable, Protocol


class RecordingError(RuntimeError):
    """Raised when a recording session cannot be safely completed."""


class RecorderState(StrEnum):
    IDLE = "IDLE"
    RECORDING = "RECORDING"
    PAUSED = "PAUSED"
    STOPPED = "STOPPED"
    FAILED = "FAILED"


@dataclass(frozen=True)
class RecordingConfig:
    sample_rate: int = 48_000
    channels: int = 1
    dtype: str = "int16"
    sample_width_bytes: int = 2
    blocksize: int = 2_048
    queue_blocks: int = 256
    device_id: int | None = None

    def validate(self) -> None:
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        if self.channels != 1:
            raise ValueError("Stage 1 supports mono recording only")
        if self.dtype != "int16" or self.sample_width_bytes != 2:
            raise ValueError("Stage 1 WAV recording requires signed 16-bit PCM")
        if self.blocksize <= 0 or self.queue_blocks <= 0:
            raise ValueError("blocksize and queue_blocks must be positive")


@dataclass(frozen=True)
class RecordingResult:
    file_path: Path
    duration_sec: float
    sample_rate: int
    channels: int
    sample_width_bytes: int
    file_size: int
    sha256: str
    format: str = "WAV"


AudioCallback = Callable[[bytes | bytearray | memoryview, int, Any, Any], None]


class InputStream(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def close(self) -> None: ...


class StreamFactory(Protocol):
    def open(self, *, config: RecordingConfig, callback: AudioCallback) -> InputStream: ...


class SoundDeviceStreamFactory:
    def __init__(self) -> None:
        try:
            import sounddevice as sd
        except ImportError as exc:  # pragma: no cover - runtime dependency path
            raise RecordingError(
                "sounddevice is not installed. Run `pip install -e \".[dev]\"`."
            ) from exc
        self._sd = sd

    def open(self, *, config: RecordingConfig, callback: AudioCallback) -> InputStream:
        return self._sd.RawInputStream(
            samplerate=config.sample_rate,
            blocksize=config.blocksize,
            device=config.device_id,
            channels=config.channels,
            dtype=config.dtype,
            callback=callback,
        )


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


class AudioRecorder:
    """Thread-safe PCM16 WAV recorder with pause/resume and safe finalization.

    The PortAudio callback only copies audio bytes into a bounded queue. Disk I/O is
    performed on a separate writer thread so the realtime callback never waits for
    filesystem writes. A completed file becomes visible at ``final_path`` only after
    the stream and WAV writer have closed successfully.
    """

    _SENTINEL = object()

    def __init__(
        self,
        *,
        final_path: str | Path,
        temp_dir: str | Path,
        config: RecordingConfig,
        stream_factory: StreamFactory | None = None,
    ) -> None:
        config.validate()
        self.final_path = Path(final_path).resolve()
        self.temp_dir = Path(temp_dir).resolve()
        self.config = config
        self.stream_factory = stream_factory or SoundDeviceStreamFactory()

        self._state = RecorderState.IDLE
        self._state_lock = threading.RLock()
        self._paused = threading.Event()
        self._stop_writer = threading.Event()
        self._queue: queue.Queue[bytes | object] = queue.Queue(maxsize=config.queue_blocks)
        self._stream: InputStream | None = None
        self._writer_thread: threading.Thread | None = None
        self._temp_path: Path | None = None
        self._frames_captured = 0
        self._frames_lock = threading.Lock()
        self._level_lock = threading.Lock()
        self._input_level = 0.0
        self._fatal_error: str | None = None
        self._stream_warnings: list[str] = []

    @property
    def state(self) -> RecorderState:
        with self._state_lock:
            return self._state

    @property
    def position_sec(self) -> float:
        with self._frames_lock:
            frames = self._frames_captured
        return frames / self.config.sample_rate

    @property
    def stream_warnings(self) -> tuple[str, ...]:
        return tuple(self._stream_warnings)

    @property
    def input_level(self) -> float:
        """Approximate current input peak as a normalized 0.0..1.0 value.

        This is intended for the GUI level meter, not for scientific audio
        measurement. Sampling is deliberately sparse to keep the realtime callback
        lightweight.
        """
        with self._level_lock:
            return self._input_level

    def _set_state(self, state: RecorderState) -> None:
        with self._state_lock:
            self._state = state

    def _audio_callback(self, indata: Any, frames: int, _time_info: Any, status: Any) -> None:
        if status:
            self._stream_warnings.append(str(status))
        if self._paused.is_set():
            with self._level_lock:
                self._input_level = 0.0
            return

        payload = bytes(indata)
        try:
            samples = memoryview(payload).cast("h")
            if samples:
                step = max(1, len(samples) // 64)
                peak = max(abs(int(samples[i])) for i in range(0, len(samples), step))
                level = min(1.0, peak / 32767.0)
                with self._level_lock:
                    self._input_level = max(level, self._input_level * 0.72)
        except (TypeError, ValueError):
            pass
        try:
            self._queue.put_nowait(payload)
        except queue.Full:
            self._fatal_error = (
                "Audio writer queue overflowed; recording integrity cannot be guaranteed."
            )
            return

        with self._frames_lock:
            self._frames_captured += int(frames)

    def _writer_loop(self) -> None:
        assert self._temp_path is not None
        try:
            with wave.open(str(self._temp_path), "wb") as wav:
                wav.setnchannels(self.config.channels)
                wav.setsampwidth(self.config.sample_width_bytes)
                wav.setframerate(self.config.sample_rate)

                while True:
                    item = self._queue.get()
                    try:
                        if item is self._SENTINEL:
                            return
                        wav.writeframesraw(item)  # type: ignore[arg-type]
                    finally:
                        self._queue.task_done()
        except Exception as exc:
            self._fatal_error = f"WAV writer failed: {exc}"
            self._stop_writer.set()

    def start(self) -> None:
        if self.state != RecorderState.IDLE:
            raise RecordingError(f"Cannot start recorder from state {self.state}")
        if self.final_path.exists():
            raise RecordingError(f"Master audio already exists and will not be overwritten: {self.final_path}")

        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.final_path.parent.mkdir(parents=True, exist_ok=True)
        self._temp_path = self.temp_dir / f".{self.final_path.stem}.{os.getpid()}.part.wav"
        if self._temp_path.exists():
            self._temp_path.unlink()

        self._writer_thread = threading.Thread(
            target=self._writer_loop,
            name="lecturevault-wav-writer",
            daemon=True,
        )
        self._writer_thread.start()

        try:
            self._stream = self.stream_factory.open(
                config=self.config,
                callback=self._audio_callback,
            )
            self._stream.start()
        except Exception as exc:
            self._fatal_error = f"Audio input stream failed to start: {exc}"
            self._finish_writer()
            self._set_state(RecorderState.FAILED)
            raise RecordingError(self._fatal_error) from exc

        self._set_state(RecorderState.RECORDING)

    def pause(self) -> None:
        if self.state != RecorderState.RECORDING:
            raise RecordingError(f"Cannot pause recorder from state {self.state}")
        self._paused.set()
        with self._level_lock:
            self._input_level = 0.0
        self._set_state(RecorderState.PAUSED)

    def resume(self) -> None:
        if self.state != RecorderState.PAUSED:
            raise RecordingError(f"Cannot resume recorder from state {self.state}")
        self._paused.clear()
        self._set_state(RecorderState.RECORDING)

    def _finish_writer(self) -> None:
        if self._writer_thread is None:
            return
        try:
            self._queue.put(self._SENTINEL, timeout=2.0)
        except queue.Full:
            self._fatal_error = self._fatal_error or "Could not stop WAV writer queue safely."
        self._writer_thread.join(timeout=10.0)
        if self._writer_thread.is_alive():
            self._fatal_error = self._fatal_error or "WAV writer did not stop within timeout."

    def _close_stream(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is None:
            return
        try:
            stream.stop()
        finally:
            stream.close()

    def _move_failed_temp(self) -> Path | None:
        if self._temp_path is None or not self._temp_path.exists():
            return None
        failed = self.temp_dir / f"{self.final_path.stem}.failed.wav"
        counter = 2
        while failed.exists():
            failed = self.temp_dir / f"{self.final_path.stem}.failed_v{counter}.wav"
            counter += 1
        self._temp_path.replace(failed)
        return failed

    def stop(self) -> RecordingResult:
        if self.state not in {RecorderState.RECORDING, RecorderState.PAUSED}:
            raise RecordingError(f"Cannot stop recorder from state {self.state}")

        try:
            self._close_stream()
        except Exception as exc:
            self._fatal_error = self._fatal_error or f"Audio input stream failed to close: {exc}"

        self._finish_writer()

        if self._fatal_error:
            failed_path = self._move_failed_temp()
            self._set_state(RecorderState.FAILED)
            suffix = f" Partial audio preserved at: {failed_path}" if failed_path else ""
            raise RecordingError(self._fatal_error + suffix)

        if self._temp_path is None or not self._temp_path.exists():
            self._set_state(RecorderState.FAILED)
            raise RecordingError("Temporary WAV file is missing after recording.")

        duration_sec = self.position_sec
        if duration_sec <= 0:
            failed_path = self._move_failed_temp()
            self._set_state(RecorderState.FAILED)
            raise RecordingError(f"Recording contains no captured audio. Partial file: {failed_path}")

        # Re-open the WAV before publication to validate its finalized header.
        try:
            with wave.open(str(self._temp_path), "rb") as wav:
                if wav.getnchannels() != self.config.channels:
                    raise RecordingError("Finalized WAV channel count mismatch")
                if wav.getframerate() != self.config.sample_rate:
                    raise RecordingError("Finalized WAV sample-rate mismatch")
                if wav.getsampwidth() != self.config.sample_width_bytes:
                    raise RecordingError("Finalized WAV sample-width mismatch")
                if wav.getnframes() <= 0:
                    raise RecordingError("Finalized WAV contains zero frames")
        except Exception as exc:
            failed_path = self._move_failed_temp()
            self._set_state(RecorderState.FAILED)
            raise RecordingError(f"Final WAV validation failed: {exc}. Partial file: {failed_path}") from exc

        if self.final_path.exists():
            self._set_state(RecorderState.FAILED)
            raise RecordingError(f"Master audio appeared during recording; refusing overwrite: {self.final_path}")

        os.replace(self._temp_path, self.final_path)
        self._set_state(RecorderState.STOPPED)
        return RecordingResult(
            file_path=self.final_path,
            duration_sec=duration_sec,
            sample_rate=self.config.sample_rate,
            channels=self.config.channels,
            sample_width_bytes=self.config.sample_width_bytes,
            file_size=self.final_path.stat().st_size,
            sha256=sha256_file(self.final_path),
        )

    def abort(self, *, reason: str = "recording_aborted") -> Path | None:
        if self.state in {RecorderState.STOPPED, RecorderState.FAILED, RecorderState.IDLE}:
            return None
        self._fatal_error = self._fatal_error or reason
        try:
            self._close_stream()
        except Exception:
            pass
        self._finish_writer()
        failed_path = self._move_failed_temp()
        self._set_state(RecorderState.FAILED)
        return failed_path
