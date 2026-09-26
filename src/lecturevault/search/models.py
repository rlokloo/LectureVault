from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SearchEvidence:
    evidence_pk: str
    claim_pk: str
    source_type: str
    segment_id: str | None
    excerpt: str
    start_sec: float | None
    end_sec: float | None
    resource_pk: str | None
    version_pk: str | None
    block_pk: str | None
    locator_json: str | None


@dataclass(frozen=True)
class SearchClaim:
    claim_pk: str
    claim_id: str
    claim_text: str
    source_language: str | None
    claim_category: str
    evidence: tuple[SearchEvidence, ...]


@dataclass(frozen=True)
class SearchSummary:
    summary_unit_pk: str
    pair_id: str
    language: str
    text: str


@dataclass(frozen=True)
class SearchRelationEvidence:
    relation_evidence_pk: str
    claim_pk: str
    evidence_pk: str


@dataclass(frozen=True)
class SearchRelation:
    relation_pk: str
    relation_type: str
    source_concept_pk: str
    source_name: str
    target_concept_pk: str
    target_name: str
    rationale: str
    direction: str
    evidence: tuple[SearchRelationEvidence, ...]


@dataclass(frozen=True)
class SearchHit:
    rank: int
    score: float
    channel: str
    lecture_id: str
    lecture_date: str
    graph_run_pk: str
    section_pk: str
    concept_id: str
    concept_class: str
    display_name_en: str
    display_name_ko: str
    knowledge_concept_pk: str | None
    gate_status: str | None
    match_types: tuple[str, ...]
    claims: tuple[SearchClaim, ...]
    summaries: tuple[SearchSummary, ...]
    relations: tuple[SearchRelation, ...]


@dataclass(frozen=True)
class SearchResponse:
    search_corpus_run_pk: str
    query: str
    result_count: int
    hits: tuple[SearchHit, ...]
