from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import hashlib
import wave


@dataclass(frozen=True)
class AudioValidationResult:
    valid: bool
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    file_path: str
    file_size: int
    sha256: str
    format: str
    sample_rate: int
    channels: int
    sample_width_bytes: int
    frame_count: int
    duration_sec: float
    compression_type: str

    def to_dict(self) -> dict:
        data = asdict(self)
        data["errors"] = list(self.errors)
        data["warnings"] = list(self.warnings)
        return data


def sha256_file(path: str | Path, *, block_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            block = handle.read(block_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def validate_master_wav(
    path: str | Path,
    *,
    expected_sha256: str | None = None,
    expected_sample_rate: int | None = None,
    expected_channels: int | None = None,
    expected_duration_sec: float | None = None,
    duration_tolerance_sec: float = 0.25,
) -> AudioValidationResult:
    file_path = Path(path).resolve()
    errors: list[str] = []
    warnings: list[str] = []

    if not file_path.exists():
        return AudioValidationResult(
            valid=False,
            errors=("FILE_NOT_FOUND",),
            warnings=(),
            file_path=str(file_path),
            file_size=0,
            sha256="",
            format="WAV",
            sample_rate=0,
            channels=0,
            sample_width_bytes=0,
            frame_count=0,
            duration_sec=0.0,
            compression_type="UNKNOWN",
        )

    file_size = file_path.stat().st_size
    if file_size <= 44:
        errors.append("FILE_TOO_SMALL")

    actual_sha256 = sha256_file(file_path)
    sample_rate = 0
    channels = 0
    sample_width = 0
    frame_count = 0
    duration_sec = 0.0
    compression = "UNKNOWN"

    try:
        with wave.open(str(file_path), "rb") as wav:
            sample_rate = int(wav.getframerate())
            channels = int(wav.getnchannels())
            sample_width = int(wav.getsampwidth())
            frame_count = int(wav.getnframes())
            compression = str(wav.getcomptype())
            duration_sec = frame_count / sample_rate if sample_rate > 0 else 0.0
    except (wave.Error, EOFError) as exc:
        errors.append(f"INVALID_WAV:{exc}")

    if compression not in {"NONE", "UNKNOWN"}:
        errors.append(f"UNSUPPORTED_COMPRESSION:{compression}")
    if sample_rate <= 0:
        errors.append("INVALID_SAMPLE_RATE")
    elif sample_rate < 8_000 or sample_rate > 192_000:
        warnings.append(f"UNUSUAL_SAMPLE_RATE:{sample_rate}")
    if channels != 1:
        errors.append(f"EXPECTED_MONO:channels={channels}")
    if sample_width != 2:
        errors.append(f"EXPECTED_PCM16:sample_width={sample_width}")
    if frame_count <= 0 or duration_sec <= 0:
        errors.append("EMPTY_AUDIO")

    if expected_sha256 and actual_sha256.lower() != expected_sha256.lower():
        errors.append("SHA256_MISMATCH")
    if expected_sample_rate and sample_rate != expected_sample_rate:
        errors.append(
            f"SAMPLE_RATE_MISMATCH:expected={expected_sample_rate}:actual={sample_rate}"
        )
    if expected_channels and channels != expected_channels:
        errors.append(
            f"CHANNEL_MISMATCH:expected={expected_channels}:actual={channels}"
        )
    if expected_duration_sec is not None and abs(duration_sec - expected_duration_sec) > duration_tolerance_sec:
        errors.append(
            "DURATION_MISMATCH:"
            f"expected={expected_duration_sec:.3f}:actual={duration_sec:.3f}"
        )

    return AudioValidationResult(
        valid=not errors,
        errors=tuple(errors),
        warnings=tuple(warnings),
        file_path=str(file_path),
        file_size=file_size,
        sha256=actual_sha256,
        format="WAV",
        sample_rate=sample_rate,
        channels=channels,
        sample_width_bytes=sample_width,
        frame_count=frame_count,
        duration_sec=duration_sec,
        compression_type=compression,
    )
