from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class LexiconSource:
    source_type: str
    text: str
    weight: float
    resource_pk: str | None = None
    version_pk: str | None = None
    block_pk: str | None = None
    visual_pk: str | None = None
    analysis_pk: str | None = None
    resource_type: str | None = None
    resource_name: str | None = None
    locator: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LexiconEvidenceData:
    source_type: str
    matched_text: str
    weight: float
    resource_pk: str | None = None
    version_pk: str | None = None
    block_pk: str | None = None
    visual_pk: str | None = None
    analysis_pk: str | None = None
    resource_type: str | None = None
    resource_name: str | None = None
    locator: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class LexiconTermData:
    canonical_term: str
    normalized_term: str
    term_type: str
    score: float
    occurrence_count: int
    resource_count: int
    visual_support_count: int
    aliases: tuple[str, ...]
    evidence: tuple[LexiconEvidenceData, ...]


@dataclass(frozen=True)
class LexiconBuildResult:
    build_pk: str
    course_code: str
    term: str
    input_hash: str
    extractor_version: str
    artifact_path: Path
    reused: bool
    term_count: int
    alias_count: int
    evidence_count: int
    visual_analysis_count: int


@dataclass(frozen=True)
class KeywordSelection:
    term_pk: str
    canonical_term: str
    aliases: tuple[str, ...]
    base_score: float
    selection_score: float
    reasons: tuple[str, ...]
    priority_tier: tuple[int, int, int, int] = (0, 0, 0, 0)
    semantic_relevance: str | None = None
    semantic_rank: int = 0
    semantic_reason: str | None = None


@dataclass(frozen=True)
class KeywordEmission:
    value: str
    term_pk: str
    kind: str
