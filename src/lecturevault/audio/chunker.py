from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path
import hashlib
import math
import wave

from .vad import SpeechInterval


@dataclass(frozen=True)
class AudioChunk:
    chunk_id: str
    source_start_sec: float
    source_end_sec: float
    duration_sec: float
    speech_ratio: float
    file_path: str | None = None
    file_size: int | None = None
    sha256: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class ChunkPlan:
    target_duration_sec: float
    effective_duration_sec: float
    overlap_sec: float
    max_chunk_bytes: int
    chunks: tuple[AudioChunk, ...]

    def to_dict(self) -> dict:
        return {
            "target_duration_sec": self.target_duration_sec,
            "effective_duration_sec": self.effective_duration_sec,
            "overlap_sec": self.overlap_sec,
            "max_chunk_bytes": self.max_chunk_bytes,
            "chunks": [chunk.to_dict() for chunk in self.chunks],
        }


def _speech_overlap(start: float, end: float, intervals: tuple[SpeechInterval, ...]) -> float:
    total = 0.0
    for interval in intervals:
        left = max(start, interval.start_sec)
        right = min(end, interval.end_sec)
        if right > left:
            total += right - left
    return total


def build_chunk_plan(
    *,
    duration_sec: float,
    sample_rate: int,
    channels: int,
    sample_width_bytes: int,
    speech_intervals: tuple[SpeechInterval, ...],
    target_duration_sec: float = 210.0,
    overlap_sec: float = 10.0,
    max_chunk_bytes: int = 22_000_000,
    min_speech_ratio: float = 0.001,
) -> ChunkPlan:
    if duration_sec <= 0:
        raise ValueError("duration_sec must be > 0")
    if overlap_sec < 0:
        raise ValueError("overlap_sec must be >= 0")
    bytes_per_sec = sample_rate * channels * sample_width_bytes
    if bytes_per_sec <= 0:
        raise ValueError("Invalid PCM byte rate")

    max_duration_by_size = max(1.0, (max_chunk_bytes - 1024) / bytes_per_sec)
    effective_duration = min(float(target_duration_sec), float(max_duration_by_size))
    if overlap_sec >= effective_duration:
        raise ValueError("overlap_sec must be smaller than effective chunk duration")

    step = effective_duration - overlap_sec
    chunks: list[AudioChunk] = []
    start = 0.0
    index = 1
    while start < duration_sec - 1e-9:
        end = min(duration_sec, start + effective_duration)
        chunk_duration = max(0.0, end - start)
        speech_sec = _speech_overlap(start, end, speech_intervals)
        speech_ratio = speech_sec / chunk_duration if chunk_duration > 0 else 0.0
        if speech_ratio >= min_speech_ratio:
            chunks.append(
                AudioChunk(
                    chunk_id=f"C{index:04d}",
                    source_start_sec=start,
                    source_end_sec=end,
                    duration_sec=chunk_duration,
                    speech_ratio=speech_ratio,
                )
            )
            index += 1
        if end >= duration_sec:
            break
        start += step

    return ChunkPlan(
        target_duration_sec=float(target_duration_sec),
        effective_duration_sec=effective_duration,
        overlap_sec=float(overlap_sec),
        max_chunk_bytes=int(max_chunk_bytes),
        chunks=tuple(chunks),
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def materialize_chunk_plan(
    master_path: str | Path,
    plan: ChunkPlan,
    *,
    output_dir: str | Path,
) -> ChunkPlan:
    master = Path(master_path).resolve()
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)

    for stale in out.glob("C*.wav"):
        stale.unlink()

    materialized: list[AudioChunk] = []
    with wave.open(str(master), "rb") as src:
        params = src.getparams()
        sample_rate = src.getframerate()
        for chunk in plan.chunks:
            start_frame = int(round(chunk.source_start_sec * sample_rate))
            end_frame = int(round(chunk.source_end_sec * sample_rate))
            frame_count = max(0, end_frame - start_frame)
            path = out / f"{chunk.chunk_id}_{start_frame}_{end_frame}.wav"
            src.setpos(min(start_frame, src.getnframes()))
            raw = src.readframes(frame_count)
            with wave.open(str(path), "wb") as dst:
                dst.setnchannels(params.nchannels)
                dst.setsampwidth(params.sampwidth)
                dst.setframerate(params.framerate)
                dst.setcomptype("NONE", "not compressed")
                dst.writeframes(raw)
            size = path.stat().st_size
            if size > plan.max_chunk_bytes:
                raise ValueError(
                    f"Materialized chunk exceeds configured byte cap: {path.name}={size}"
                )
            materialized.append(
                AudioChunk(
                    chunk_id=chunk.chunk_id,
                    source_start_sec=chunk.source_start_sec,
                    source_end_sec=chunk.source_end_sec,
                    duration_sec=chunk.duration_sec,
                    speech_ratio=chunk.speech_ratio,
                    file_path=str(path),
                    file_size=size,
                    sha256=_sha256(path),
                )
            )

    return ChunkPlan(
        target_duration_sec=plan.target_duration_sec,
        effective_duration_sec=plan.effective_duration_sec,
        overlap_sec=plan.overlap_sec,
        max_chunk_bytes=plan.max_chunk_bytes,
        chunks=tuple(materialized),
    )
