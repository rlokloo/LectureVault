from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class MarkerType(StrEnum):
    IMPORTANT = "IMPORTANT"
    UNCLEAR = "UNCLEAR"
    EXAM = "EXAM"


@dataclass(frozen=True)
class MarkerRequest:
    marker_type: MarkerType
    note: str | None = None


def parse_marker_type(value: str) -> MarkerType:
    normalized = value.strip().upper()
    aliases = {
        "I": MarkerType.IMPORTANT,
        "IMPORTANT": MarkerType.IMPORTANT,
        "U": MarkerType.UNCLEAR,
        "UNCLEAR": MarkerType.UNCLEAR,
        "E": MarkerType.EXAM,
        "EXAM": MarkerType.EXAM,
    }
    try:
        return aliases[normalized]
    except KeyError as exc:
        allowed = ", ".join(marker.value for marker in MarkerType)
        raise ValueError(f"Unknown marker type {value!r}; expected one of: {allowed}") from exc
