from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from .models import ParsedResourceData, ResourceCandidate


class ResourceParser(ABC):
    name = "base"
    version = "1.0"

    @abstractmethod
    def supports(self, candidate: ResourceCandidate) -> bool:
        raise NotImplementedError

    @abstractmethod
    def parse(self, candidate: ResourceCandidate, *, max_block_chars: int) -> ParsedResourceData:
        raise NotImplementedError


def truncate_text(text: str, max_chars: int) -> tuple[str, bool]:
    normalized = text.replace("\x00", "").strip()
    if len(normalized) <= max_chars:
        return normalized, False
    suffix = "\n\n[TRUNCATED BY LECTUREVAULT]"
    return normalized[: max(0, max_chars - len(suffix))] + suffix, True


def extension(candidate: ResourceCandidate) -> str:
    if candidate.is_url:
        return ""
    return Path(candidate.source).suffix.lower()
