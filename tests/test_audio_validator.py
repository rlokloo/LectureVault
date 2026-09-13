from __future__ import annotations

import math
from pathlib import Path
import wave

import numpy as np

from lecturevault.audio.validator import sha256_file, validate_master_wav


def _write_sine(path: Path, *, sample_rate: int = 48000, seconds: float = 1.0) -> None:
    t = np.arange(int(sample_rate * seconds), dtype=np.float64) / sample_rate
    samples = (0.25 * 32767 * np.sin(2 * math.pi * 440 * t)).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(samples.tobytes())


def test_validate_master_wav_matches_expected_contract(tmp_path):
    path = tmp_path / "test.wav"
    _write_sine(path, seconds=1.25)
    digest = sha256_file(path)
    result = validate_master_wav(
        path,
        expected_sha256=digest,
        expected_sample_rate=48000,
        expected_channels=1,
        expected_duration_sec=1.25,
    )
    assert result.valid
    assert result.sample_width_bytes == 2
    assert result.channels == 1
    assert abs(result.duration_sec - 1.25) < 0.01
