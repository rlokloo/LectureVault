from __future__ import annotations

from dataclasses import dataclass
import keyword
import re
from typing import Iterable

from lecturevault.db.models import ResourceBlock
from lecturevault.db.repository import LectureVaultRepository


CODE_IDENTIFIER_VERSION = "stage77-code-identifiers-v1"

# Stage 7.7 v1 is intentionally narrow: automatic detection is limited to
# uppercase code-like identifiers/tickers/acronyms that are explicitly present
# in a currently bound PRIMARY notebook code cell. Broader function/variable
# names can be added later without weakening the precision-first contract.
_STRICT_CODE_IDENTIFIER_RE = re.compile(r"^[A-Z][A-Z0-9]{1,11}$")
_CODE_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9]{1,11})(?![A-Za-z0-9_])")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_]{1,63}")

# Common all-caps programming/data tokens that are too generic to be useful as
# spoken identifier corrections. This list is deliberately small; evidence and
# context still do most of the filtering.
_BLOCKED_IDENTIFIERS = frozenset({
    "TRUE", "FALSE", "NONE", "NULL", "NAN", "INF", "CSV", "JSON", "HTML",
    "HTTP", "HTTPS", "UTF", "ASCII", "URL", "URI", "API", "ID", "OK",
})

_CONTEXT_STOPWORDS = frozenset({
    "and", "the", "for", "from", "with", "this", "that", "then", "than", "into",
    "use", "using", "used", "will", "would", "can", "could", "should", "just",
    "also", "here", "there", "have", "has", "had", "are", "was", "were", "is",
    "be", "been", "being", "our", "your", "their", "its", "not", "you", "we",
    "they", "them", "these", "those", "like", "let", "say", "example", "basically",
    "import", "as", "if", "else", "return", "in", "on", "of", "to", "by", "or",
    "a", "an", "it", "i", "so", "now", "once", "first", "one", "more", "below",
}) | frozenset(keyword.kwlist)


@dataclass(frozen=True)
class PrimaryCodeEvidence:
    resource_pk: str
    version_pk: str
    block_pk: str
    block_type: str
    excerpt: str
    matched_text: str
    weight: float
    exact_surface: bool


@dataclass(frozen=True)
class VerifiedCodeIdentifier:
    surface: str
    identifier_kind: str
    evidence: tuple[PrimaryCodeEvidence, ...]
    context_terms: frozenset[str]

    @property
    def normalized(self) -> str:
        return self.surface.casefold()

    @property
    def exact_evidence_count(self) -> int:
        return sum(item.exact_surface for item in self.evidence)


def is_strict_code_identifier(value: str) -> bool:
    text = str(value).strip()
    return bool(_STRICT_CODE_IDENTIFIER_RE.fullmatch(text)) and text not in _BLOCKED_IDENTIFIERS


def context_terms(text: str) -> frozenset[str]:
    values = set()
    for token in _WORD_RE.findall(str(text)):
        normalized = token.casefold()
        if len(normalized) < 3 or normalized in _CONTEXT_STOPWORDS:
            continue
        values.add(normalized)
    return frozenset(values)


def _excerpt(block: ResourceBlock, surface: str, *, max_chars: int = 420) -> str:
    text = str(block.text).replace("\r\n", "\n").strip()
    if len(text) <= max_chars:
        return text
    match = re.search(re.escape(surface), text, flags=re.IGNORECASE)
    if match is None:
        return text[: max_chars - 1] + "…"
    half = max_chars // 2
    start = max(0, match.start() - half)
    end = min(len(text), start + max_chars)
    start = max(0, end - max_chars)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def primary_notebook_code_blocks(
    repository: LectureVaultRepository,
    *,
    lecture_pk: str,
) -> tuple[ResourceBlock, ...]:
    blocks: list[ResourceBlock] = []
    for binding in repository.list_lecture_resource_bindings(lecture_pk):
        if binding.role != "PRIMARY":
            continue
        for block in repository.list_resource_blocks(version_pk=binding.version_pk):
            if block.block_type == "NOTEBOOK_CODE":
                blocks.append(block)
    return tuple(blocks)


def extract_verified_code_identifiers(
    repository: LectureVaultRepository,
    *,
    lecture_pk: str,
) -> tuple[VerifiedCodeIdentifier, ...]:
    """Extract narrow, verified code identifiers from bound PRIMARY notebooks.

    A surface enters the Stage 7.7 universe only when its exact uppercase form is
    present in a NOTEBOOK_CODE block. Additional case-insensitive occurrences
    (for example the ``aapl`` variable corresponding to ``AAPL``) enrich context
    but never create a candidate on their own.
    """

    blocks = primary_notebook_code_blocks(repository, lecture_pk=lecture_pk)
    exact_surfaces: set[str] = set()
    for block in blocks:
        exact_surfaces.update(
            token for token in _CODE_TOKEN_RE.findall(block.text)
            if is_strict_code_identifier(token)
        )

    candidates: list[VerifiedCodeIdentifier] = []
    for surface in sorted(exact_surfaces):
        boundary = re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(surface)}(?![A-Za-z0-9_])",
            flags=re.IGNORECASE,
        )
        exact_boundary = re.compile(
            rf"(?<![A-Za-z0-9_]){re.escape(surface)}(?![A-Za-z0-9_])"
        )
        evidence: list[PrimaryCodeEvidence] = []
        aggregate_terms: set[str] = set()
        for block in blocks:
            if boundary.search(block.text) is None:
                continue
            exact = exact_boundary.search(block.text) is not None
            evidence.append(PrimaryCodeEvidence(
                resource_pk=block.resource_pk,
                version_pk=block.version_pk,
                block_pk=block.block_pk,
                block_type=block.block_type,
                excerpt=_excerpt(block, surface),
                matched_text=surface,
                weight=4.0 if exact else 2.5,
                exact_surface=exact,
            ))
            aggregate_terms.update(context_terms(block.text))
        if not any(item.exact_surface for item in evidence):
            continue
        # Keep exact case-sensitive code evidence first. The resolver's AUTO
        # gate independently re-verifies the persisted candidate against the
        # source block, but deterministic ordering makes audits and prompts
        # easier to inspect and keeps the strongest provenance first.
        evidence.sort(
            key=lambda item: (
                not item.exact_surface,
                item.resource_pk,
                item.version_pk,
                item.block_pk,
            )
        )
        aggregate_terms.discard(surface.casefold())
        candidates.append(VerifiedCodeIdentifier(
            surface=surface,
            identifier_kind="UPPERCASE_PRIMARY_NOTEBOOK_IDENTIFIER",
            evidence=tuple(evidence),
            context_terms=frozenset(aggregate_terms),
        ))
    return tuple(candidates)


def code_context_overlap(
    candidate: VerifiedCodeIdentifier,
    transcript_texts: Iterable[str],
    *,
    raw_text: str = "",
) -> tuple[float, tuple[str, ...]]:
    transcript_terms: set[str] = set()
    for text in transcript_texts:
        transcript_terms.update(context_terms(text))
    transcript_terms.discard(candidate.surface.casefold())
    transcript_terms.discard(str(raw_text).casefold())
    candidate_terms = getattr(candidate, "context_terms", None)
    if candidate_terms is None:
        candidate_terms = getattr(candidate, "code_context_terms", frozenset())
    overlap = tuple(sorted(transcript_terms & set(candidate_terms)))
    # Two independent anchors are enough for full context support. One anchor is
    # useful evidence but deliberately insufficient for the strongest AUTO gate.
    score = min(1.0, len(overlap) / 2.0)
    return score, overlap
