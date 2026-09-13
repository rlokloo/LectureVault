from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class STTRequest:
    audio_path: Path
    prompt: str | None = None
    keywords: tuple[str, ...] = ()
    language_hints: tuple[str, ...] = ()


@dataclass(frozen=True)
class TimedTextSegment:
    start_sec: float
    end_sec: float
    text: str


@dataclass(frozen=True)
class STTResponse:
    text: str
    detected_languages: tuple[str, ...] = ()
    timed_segments: tuple[TimedTextSegment, ...] = ()
    request_id: str | None = None
    raw_metadata: dict | None = None


class STTBackend(Protocol):
    provider: str
    model: str

    def transcribe(self, request: STTRequest) -> STTResponse:
        ...
