from __future__ import annotations

from datetime import date
import re


COURSE_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{1,15}$")
TERM_RE = re.compile(r"^[A-Za-z0-9_-]{2,16}$")


def make_lecture_id(course_code: str, term: str, lecture_date: date, sequence: int) -> str:
    """Create a stable human-readable Lecture ID.

    Example: TSDA-2026F-20260909-L04
    """
    code = course_code.strip().upper()
    normalized_term = term.strip().upper()

    if not COURSE_CODE_RE.fullmatch(code):
        raise ValueError(f"Invalid course code: {course_code!r}")
    if not TERM_RE.fullmatch(normalized_term):
        raise ValueError(f"Invalid term: {term!r}")
    if sequence < 1:
        raise ValueError("Lecture sequence must be >= 1")

    return f"{code}-{normalized_term}-{lecture_date:%Y%m%d}-L{sequence:02d}"
