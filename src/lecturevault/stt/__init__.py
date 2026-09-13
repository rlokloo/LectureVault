"""Speech-to-text backends and Stage 4 transcription pipeline."""

from .base import STTBackend, STTRequest, STTResponse, TimedTextSegment
from .processor import TranscriptionProcessor, TranscriptionResult

__all__ = [
    "STTBackend",
    "STTRequest",
    "STTResponse",
    "TimedTextSegment",
    "TranscriptionProcessor",
    "TranscriptionResult",
]
