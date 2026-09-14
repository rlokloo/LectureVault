"""Conservative, local short-form/long-form alignment (no network calls).

Inspired by Schwartz & Hearst (2003), abbreviation-definition alignment. This is a project-specific
variant, not a reproduction of the paper's benchmark or accuracy claims.
Character alignment is necessary evidence for an alias, not proof of meaning.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

ACRONYM_POLICY_VERSION = "stage611-acronym-v2"
_SHORT = re.compile(r"[A-Z][A-Z0-9]{1,9}\Z")
_PARENS = re.compile(r"\(([^()]{2,160})\)")
_WORD = re.compile(r"[A-Za-z0-9]+")
_BOUNDARY = re.compile(r"[.!?;:()\[\]{}\t•●○■▪▫◦◆◇▶▷]|\n\s*\n")
_LAYOUT_BOUNDARY = re.compile(r"[.!?;:()\[\]{}\t•●○■▪▫◦◆◇▶▷]")
_BLANK_WRAP = re.compile(r"\n\s*\n")
_CLAUSE_WORDS = {"and", "or", "but", "using", "with", "is", "are", "was", "were", "then"}


@dataclass(frozen=True)
class DefinitionCandidate:
    short_form: str
    long_form: str | None
    excerpt: str
    reason: str


def is_acronym_shape(value: str) -> bool:
    return _SHORT.fullmatch(value.strip()) is not None


def aligned_long_form(short_form: str, preceding: str) -> str | None:
    """Find the shortest suffix whose characters align right-to-left.

    The first short-form character must start a word. All content words in the
    resulting phrase must contribute a character; this rejects accidental
    cross-clause matches. Hyphens are word boundaries, not deletions.
    """
    short = short_form.strip()
    if not is_acronym_shape(short):
        return None
    value = re.sub(r"\s+", " ", preceding).strip(" ,–—-")
    words = list(_WORD.finditer(value))
    if not words or len(words) > min(len(short) + 5, len(short) * 2):
        # Keep a bounded suffix, without manufacturing any missing words.
        if not words:
            return None
        words = words[-min(len(short) + 5, len(short) * 2):]
        value = value[words[0].start():]
    position = len(value) - 1
    matched: list[int] = []
    for index in range(len(short) - 1, -1, -1):
        char = short[index].casefold()
        while position >= 0:
            word_start = position == 0 or not value[position - 1].isalnum()
            if value[position].casefold() == char and (index != 0 or word_start):
                break
            position -= 1
        if position < 0:
            return None
        matched.append(position)
        position -= 1
    start = min(matched)
    phrase = value[start:].strip()
    if len(phrase) <= len(short) or phrase.upper() == short:
        return None
    matched_set = set(matched)
    for word in _WORD.finditer(value, start):
        token = word.group().casefold()
        if token in _CLAUSE_WORDS:
            return None
        if token not in {"a", "an", "the", "of", "in", "for", "to"}:
            if not any(i in matched_set for i in range(word.start(), word.end())):
                return None
    return phrase


def _sparse_layout_prefix(text: str, before: int) -> str | None:
    """Recover a short LF immediately before ``(SF)`` in PDF-like sparse text.

    Some PDF parsers emit every displayed token as ``word\n \nword``.  A normal
    blank-line rule correctly treats that as a shape boundary for PPTX/text,
    but it would lose definitions such as ``Double Exponential Smoothing
    (DES)`` in a syllabus.  The fallback is deliberately narrow:

    * at least two blank-wrap gaps must occur locally (not one ordinary blank line),
    * punctuation and common bullet glyphs remain hard boundaries,
    * only the last eight non-empty physical lines are considered.

    This reconstructs local layout text without crossing a bullet/shape boundary.
    """
    local = (text or "")[max(0, before - 320):before]
    if len(_BLANK_WRAP.findall(local)) < 2:
        return None
    segment = _LAYOUT_BOUNDARY.split(local)[-1]
    if len(_BLANK_WRAP.findall(segment)) < 2:
        return None
    lines = [re.sub(r"\s+", " ", line).strip() for line in segment.splitlines() if line.strip()]
    if not lines:
        return None
    return " ".join(lines[-8:]).strip()


def definition_candidates(text: str) -> tuple[DefinitionCandidate, ...]:
    """Inspect written LF (SF) and SF (LF) pairs within a single source block.

    Single newlines may be a wrapped phrase; ordinary blank lines and punctuation
    are hard boundaries.  A narrowly-scoped sparse-layout fallback handles PDF
    token streams separated by repeated blank wraps without crossing bullets.
    Rejected candidates are retained for audit.
    """
    result: list[DefinitionCandidate] = []
    for match in _PARENS.finditer(text or ""):
        inner = match.group(1).strip()
        prefix = (text or "")[max(0, match.start() - 240):match.start()]
        prefix = _BOUNDARY.split(prefix)[-1].strip()
        if is_acronym_shape(inner):
            # At most three normal physical lines, never a blank-line/shape boundary.
            prefix = "\n".join(prefix.splitlines()[-3:])
            phrase = aligned_long_form(inner, prefix)
            reason = "aligned_written_definition" if phrase else "short_long_alignment_failed"
            excerpt_prefix = prefix
            if phrase is None:
                sparse = _sparse_layout_prefix(text or "", match.start())
                if sparse:
                    phrase = aligned_long_form(inner, sparse)
                    if phrase:
                        reason = "aligned_sparse_layout_definition"
                        excerpt_prefix = sparse
            result.append(DefinitionCandidate(
                inner, phrase, (excerpt_prefix + " " + match.group(0)).strip()[-400:], reason,
            ))
        else:
            before = re.search(r"\b([A-Z][A-Z0-9]{1,9})\s*$", prefix)
            if before is None or _BOUNDARY.search(inner):
                continue
            short = before.group(1)
            phrase = aligned_long_form(short, inner)
            # In reversed syntax the whole parenthesized long form must match.
            if phrase and re.sub(r"\s+", " ", inner).strip() != phrase:
                phrase = None
            result.append(DefinitionCandidate(
                short, phrase, f"{short} ({inner})",
                "aligned_written_definition" if phrase else "short_long_alignment_failed",
            ))
    return tuple(result)
