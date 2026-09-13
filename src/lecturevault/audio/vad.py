from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import math
import wave

import numpy as np


@dataclass(frozen=True)
class SpeechInterval:
    start_sec: float
    end_sec: float

    @property
    def duration_sec(self) -> float:
        return max(0.0, self.end_sec - self.start_sec)


@dataclass(frozen=True)
class VadResult:
    method: str
    frame_ms: int
    threshold_dbfs: float
    noise_floor_proxy_dbfs: float
    speech_ratio: float
    intervals: tuple[SpeechInterval, ...]

    def to_dict(self) -> dict:
        return {
            "method": self.method,
            "frame_ms": self.frame_ms,
            "threshold_dbfs": self.threshold_dbfs,
            "noise_floor_proxy_dbfs": self.noise_floor_proxy_dbfs,
            "speech_ratio": self.speech_ratio,
            "intervals": [asdict(item) | {"duration_sec": item.duration_sec} for item in self.intervals],
        }


def _frame_rms_dbfs(path: Path, frame_ms: int) -> tuple[np.ndarray, int, float]:
    db_values: list[float] = []
    with wave.open(str(path), "rb") as wav:
        sample_rate = wav.getframerate()
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1:
            raise ValueError("Energy VAD expects mono PCM16 WAV.")
        frames_per_window = max(1, int(round(sample_rate * frame_ms / 1000.0)))
        total_frames = wav.getnframes()
        duration_sec = total_frames / sample_rate if sample_rate else 0.0
        while True:
            raw = wav.readframes(frames_per_window)
            if not raw:
                break
            samples = np.frombuffer(raw, dtype="<i2").astype(np.float64, copy=False)
            if samples.size == 0:
                continue
            rms = math.sqrt(float(np.mean(samples * samples)))
            if rms <= 0:
                db_values.append(-120.0)
            else:
                db_values.append(20.0 * math.log10(max(rms / 32768.0, 1e-12)))
    return np.asarray(db_values, dtype=float), sample_rate, duration_sec


def _bridge_short_gaps(mask: np.ndarray, max_gap_frames: int) -> np.ndarray:
    result = mask.copy()
    n = len(result)
    i = 0
    while i < n:
        if result[i]:
            i += 1
            continue
        start = i
        while i < n and not result[i]:
            i += 1
        end = i
        if start > 0 and end < n and (end - start) <= max_gap_frames:
            result[start:end] = True
    return result


def _remove_short_runs(mask: np.ndarray, min_run_frames: int) -> np.ndarray:
    result = mask.copy()
    n = len(result)
    i = 0
    while i < n:
        if not result[i]:
            i += 1
            continue
        start = i
        while i < n and result[i]:
            i += 1
        end = i
        if (end - start) < min_run_frames:
            result[start:end] = False
    return result


def _mask_to_intervals(mask: np.ndarray, frame_sec: float, duration_sec: float, pad_sec: float) -> list[SpeechInterval]:
    intervals: list[SpeechInterval] = []
    n = len(mask)
    i = 0
    while i < n:
        if not mask[i]:
            i += 1
            continue
        start = i
        while i < n and mask[i]:
            i += 1
        end = i
        start_sec = max(0.0, start * frame_sec - pad_sec)
        end_sec = min(duration_sec, end * frame_sec + pad_sec)
        if intervals and start_sec <= intervals[-1].end_sec:
            previous = intervals[-1]
            intervals[-1] = SpeechInterval(previous.start_sec, max(previous.end_sec, end_sec))
        else:
            intervals.append(SpeechInterval(start_sec, end_sec))
    return intervals


def detect_speech_energy(
    path: str | Path,
    *,
    frame_ms: int = 30,
    min_speech_ms: int = 150,
    bridge_silence_ms: int = 300,
    padding_ms: int = 180,
) -> VadResult:
    values, _sample_rate, duration_sec = _frame_rms_dbfs(Path(path), frame_ms)
    if values.size == 0:
        return VadResult(
            method="adaptive_energy_v1",
            frame_ms=frame_ms,
            threshold_dbfs=-50.0,
            noise_floor_proxy_dbfs=-120.0,
            speech_ratio=0.0,
            intervals=(),
        )

    finite = values[np.isfinite(values)]
    noise_floor = float(np.percentile(finite, 20)) if finite.size else -120.0
    threshold = min(-30.0, max(-50.0, noise_floor + 10.0))
    raw_mask = values >= threshold
    bridged = _bridge_short_gaps(
        raw_mask,
        max_gap_frames=max(1, int(round(bridge_silence_ms / frame_ms))),
    )
    cleaned = _remove_short_runs(
        bridged,
        min_run_frames=max(1, int(round(min_speech_ms / frame_ms))),
    )
    frame_sec = frame_ms / 1000.0
    intervals = _mask_to_intervals(
        cleaned,
        frame_sec=frame_sec,
        duration_sec=duration_sec,
        pad_sec=padding_ms / 1000.0,
    )
    speech_ratio = float(np.mean(cleaned)) if cleaned.size else 0.0

    return VadResult(
        method="adaptive_energy_v1",
        frame_ms=frame_ms,
        threshold_dbfs=threshold,
        noise_floor_proxy_dbfs=noise_floor,
        speech_ratio=speech_ratio,
        intervals=tuple(intervals),
    )
