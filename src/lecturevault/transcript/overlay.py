from __future__ import annotations

from dataclasses import dataclass


APPLIED_RESOLUTION_STATUSES = frozenset({"AUTO_RESOLVED", "MANUALLY_ACCEPTED"})
RAW_PRESERVING_STATUSES = frozenset({"REVIEW_REQUIRED", "UNRESOLVED", "MANUALLY_REJECTED"})
ALL_RESOLUTION_STATUSES = APPLIED_RESOLUTION_STATUSES | RAW_PRESERVING_STATUSES


@dataclass(frozen=True)
class ResolutionOverlay:
    resolution_pk: str
    raw_start_char: int
    raw_end_char: int
    raw_text: str
    resolved_text: str | None
    resolution_status: str


def resolution_applies_to_text(status: str) -> bool:
    normalized = status.strip().upper()
    if normalized not in ALL_RESOLUTION_STATUSES:
        raise ValueError(f"Unsupported Stage 7 resolution status: {status}")
    return normalized in APPLIED_RESOLUTION_STATUSES


def apply_resolution_overlays(raw_text: str, overlays: list[ResolutionOverlay] | tuple[ResolutionOverlay, ...]) -> str:
    """Apply only accepted overlays while preserving RAW for unresolved states.

    This is a pure view/materialization helper. It never mutates a RAW transcript
    record. Applied overlays must point to the exact RAW substring they replace.
    """
    source = str(raw_text)
    applicable: list[ResolutionOverlay] = []
    for overlay in overlays:
        status = overlay.resolution_status.strip().upper()
        applies = resolution_applies_to_text(status)
        start = int(overlay.raw_start_char)
        end = int(overlay.raw_end_char)
        if start < 0 or end <= start or end > len(source):
            raise ValueError(f"Invalid overlay character span for {overlay.resolution_pk}")
        if source[start:end] != overlay.raw_text:
            raise ValueError(f"Overlay RAW provenance mismatch for {overlay.resolution_pk}")
        if applies:
            if overlay.resolved_text is None or overlay.resolved_text == "":
                raise ValueError(f"Applied overlay requires resolved_text: {overlay.resolution_pk}")
            applicable.append(overlay)
        elif overlay.resolved_text is not None:
            raise ValueError(
                f"RAW-preserving status {status} cannot carry resolved_text: {overlay.resolution_pk}"
            )

    ordered = sorted(applicable, key=lambda item: (item.raw_start_char, item.raw_end_char))
    previous_end = -1
    for overlay in ordered:
        if overlay.raw_start_char < previous_end:
            raise ValueError("Applied Stage 7 resolution overlays must not overlap")
        previous_end = overlay.raw_end_char

    materialized = source
    for overlay in reversed(ordered):
        materialized = (
            materialized[: overlay.raw_start_char]
            + str(overlay.resolved_text)
            + materialized[overlay.raw_end_char :]
        )
    return materialized
