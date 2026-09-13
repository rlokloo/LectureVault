from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import math
import wave

import numpy as np


_EPS = 1e-12
_INT16_SCALE = 32768.0


def _dbfs_from_rms(rms: float) -> float:
    if rms <= 0:
        return float("-inf")
    return 20.0 * math.log10(max(rms / _INT16_SCALE, _EPS))


@dataclass(frozen=True)
class AudioQualityResult:
    status: str
    warnings: tuple[str, ...]
    overall_rms_dbfs: float
    peak_dbfs: float
    clipping_ratio: float
    near_silence_ratio: float
    dc_offset_abs: float
    noise_floor_proxy_dbfs: float
    speech_level_proxy_dbfs: float
    dynamic_range_proxy_db: float
    analysis_window_ms: int

    def to_dict(self) -> dict:
        data = asdict(self)
        data["warnings"] = list(self.warnings)
        return data


def analyze_wav_quality(
    path: str | Path,
    *,
    window_ms: int = 100,
    near_silence_dbfs: float = -50.0,
    low_level_warning_dbfs: float = -38.0,
    clipping_warning_ratio: float = 0.0005,
) -> AudioQualityResult:
    window_rms_dbfs: list[float] = []
    total_sq = 0.0
    total_sum = 0.0
    total_samples = 0
    clipped = 0
    peak = 0

    with wave.open(str(Path(path)), "rb") as wav:
        sample_rate = wav.getframerate()
        channels = wav.getnchannels()
        sample_width = wav.getsampwidth()
        if sample_width != 2:
            raise ValueError("Audio quality analyzer supports PCM16 WAV only.")
        if channels != 1:
            raise ValueError("Audio quality analyzer expects mono WAV.")

        frames_per_window = max(1, int(round(sample_rate * window_ms / 1000.0)))
        while True:
            raw = wav.readframes(frames_per_window)
            if not raw:
                break
            samples = np.frombuffer(raw, dtype="<i2").astype(np.float64, copy=False)
            if samples.size == 0:
                continue
            abs_samples = np.abs(samples)
            peak = max(peak, int(abs_samples.max(initial=0)))
            clipped += int(np.count_nonzero(abs_samples >= 32760))
            total_sq += float(np.dot(samples, samples))
            total_sum += float(samples.sum())
            total_samples += int(samples.size)
            rms = math.sqrt(float(np.mean(samples * samples)))
            window_rms_dbfs.append(_dbfs_from_rms(rms))

    if total_samples == 0:
        return AudioQualityResult(
            status="FAIL",
            warnings=("NO_AUDIO_SAMPLES",),
            overall_rms_dbfs=float("-inf"),
            peak_dbfs=float("-inf"),
            clipping_ratio=0.0,
            near_silence_ratio=1.0,
            dc_offset_abs=0.0,
            noise_floor_proxy_dbfs=float("-inf"),
            speech_level_proxy_dbfs=float("-inf"),
            dynamic_range_proxy_db=0.0,
            analysis_window_ms=window_ms,
        )

    overall_rms = math.sqrt(total_sq / total_samples)
    overall_rms_dbfs = _dbfs_from_rms(overall_rms)
    peak_dbfs = 20.0 * math.log10(max(peak / _INT16_SCALE, _EPS)) if peak > 0 else float("-inf")
    clipping_ratio = clipped / total_samples
    dc_offset_abs = abs(total_sum / total_samples) / _INT16_SCALE

    finite_windows = np.asarray([v for v in window_rms_dbfs if math.isfinite(v)], dtype=float)
    if finite_windows.size:
        noise_floor = float(np.percentile(finite_windows, 20))
        speech_level = float(np.percentile(finite_windows, 90))
        near_silence_ratio = float(np.mean(finite_windows <= near_silence_dbfs))
    else:
        noise_floor = float("-inf")
        speech_level = float("-inf")
        near_silence_ratio = 1.0

    dynamic_range = (
        speech_level - noise_floor
        if math.isfinite(speech_level) and math.isfinite(noise_floor)
        else 0.0
    )

    warnings: list[str] = []
    status = "PASS"
    if overall_rms_dbfs < -65.0 or peak_dbfs < -50.0:
        status = "FAIL"
        warnings.append("AUDIO_EFFECTIVELY_SILENT")
    else:
        if overall_rms_dbfs < low_level_warning_dbfs:
            warnings.append("LOW_OVERALL_LEVEL")
        if clipping_ratio > clipping_warning_ratio:
            warnings.append("CLIPPING_DETECTED")
        if near_silence_ratio > 0.60:
            warnings.append("HIGH_NEAR_SILENCE_RATIO")
        if dc_offset_abs > 0.02:
            warnings.append("HIGH_DC_OFFSET")
        if warnings:
            status = "PASS_WITH_WARNING"

    return AudioQualityResult(
        status=status,
        warnings=tuple(warnings),
        overall_rms_dbfs=overall_rms_dbfs,
        peak_dbfs=peak_dbfs,
        clipping_ratio=clipping_ratio,
        near_silence_ratio=near_silence_ratio,
        dc_offset_abs=dc_offset_abs,
        noise_floor_proxy_dbfs=noise_floor,
        speech_level_proxy_dbfs=speech_level,
        dynamic_range_proxy_db=dynamic_range,
        analysis_window_ms=window_ms,
    )
