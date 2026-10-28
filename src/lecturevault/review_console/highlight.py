"""Safe conversion from immutable RAW transcript character spans to Qt cursors."""

from __future__ import annotations


def qt_review_span(
    segment_text: str,
    raw_text: str,
    raw_start_char: int,
    raw_end_char: int,
) -> tuple[int, int] | None:
    """Return a verified half-open UTF-16 cursor span; never guess an occurrence.

    Stage 7 stores offsets in Python string characters. QTextCursor positions
    address UTF-16 code units. Astral Unicode characters occupy two units.
    """
    if (
        not isinstance(raw_start_char, int)
        or not isinstance(raw_end_char, int)
        or isinstance(raw_start_char, bool)
        or isinstance(raw_end_char, bool)
        or raw_start_char < 0
        or raw_end_char <= raw_start_char
        or raw_end_char > len(segment_text)
        or not raw_text
        or segment_text[raw_start_char:raw_end_char] != raw_text
    ):
        return None

    def utf16_units(text: str) -> int:
        return len(text.encode("utf-16-le")) // 2

    return (
        utf16_units(segment_text[:raw_start_char]),
        utf16_units(segment_text[:raw_end_char]),
    )
