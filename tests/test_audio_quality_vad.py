from __future__ import annotations

import math
from pathlib import Path
import wave

import numpy as np

from lecturevault.audio.quality import analyze_wav_quality
from lecturevault.audio.vad import detect_speech_energy


def _write_signal(path: Path, sample_rate: int = 48000) -> None:
    silence = np.zeros(sample_rate, dtype="<i2")
    t = np.arange(sample_rate * 3, dtype=np.float64) / sample_rate
    tone = (0.18 * 32767 * np.sin(2 * math.pi * 220 * t)).astype("<i2")
    data = np.concatenate([silence, tone, silence])
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(data.tobytes())


def test_quality_and_energy_vad_find_non_silent_middle(tmp_path):
    path = tmp_path / "signal.wav"
    _write_signal(path)
    quality = analyze_wav_quality(path)
    assert quality.status in {"PASS", "PASS_WITH_WARNING"}
    assert quality.peak_dbfs > -20

    vad = detect_speech_energy(path)
    assert vad.speech_ratio > 0.3
    assert vad.intervals
    assert vad.intervals[0].start_sec < 1.2
    assert vad.intervals[-1].end_sec > 3.8
