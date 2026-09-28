from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class GroundedEvidenceItem:
    citation_id: str
    item_type: str
    channel: str
    lecture_pk: str
    lecture_id: str
    lecture_date: str
    graph_run_pk: str
    resolution_run_pk: str
    verification_run_pk: str
    section_pk: str
    concept_id: str
    display_name_en: str
    display_name_ko: str
    accepted_warning: bool
    claim_pk: str
    claim_id: str
    original_claim_text: str
    effective_claim_text: str
    override_pk: str | None
    evidence_pk: str
    evidence_role: str
    source_type: str
    canonical_pk: str | None
    canonical_text_sha256: str | None
    segment_id: str | None
    start_char: int | None
    end_char: int | None
    segment_start_char: int | None
    segment_end_char: int | None
    excerpt: str
    start_sec: float | None
    end_sec: float | None
    resource_pk: str | None
    version_pk: str | None
    block_pk: str | None
    locator_json: str | None
    source_sha256: str
    relation_pk: str | None = None
    relation_evidence_pk: str | None = None
    relation_type: str | None = None
    source_concept_name: str | None = None
    target_concept_name: str | None = None
    relation_rationale: str | None = None

    def prompt_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "citation_id": self.citation_id,
            "item_type": self.item_type,
            "channel": self.channel,
            "lecture_id": self.lecture_id,
            "lecture_date": self.lecture_date,
            "concept": {
                "concept_id": self.concept_id,
                "name_en": self.display_name_en,
                "name_ko": self.display_name_ko,
            },
            "accepted_warning": self.accepted_warning,
            "claim": {
                "claim_pk": self.claim_pk,
                "claim_id": self.claim_id,
                "text": self.effective_claim_text,
            },
            "evidence": {
                "evidence_pk": self.evidence_pk,
                "source_type": self.source_type,
                "evidence_role": self.evidence_role,
                "segment_id": self.segment_id,
                "excerpt": self.excerpt,
                "start_sec": self.start_sec,
                "end_sec": self.end_sec,
                "resource_pk": self.resource_pk,
                "version_pk": self.version_pk,
                "block_pk": self.block_pk,
                "locator_json": self.locator_json,
            },
        }
        if self.item_type == "RELATION":
            payload["relation"] = {
                "relation_pk": self.relation_pk,
                "relation_evidence_pk": self.relation_evidence_pk,
                "type": self.relation_type,
                "source": self.source_concept_name,
                "target": self.target_concept_name,
                "rationale": self.relation_rationale,
            }
        return payload


@dataclass(frozen=True)
class HeldSection:
    lecture_id: str
    graph_run_pk: str
    resolution_run_pk: str
    section_pk: str
    concept_id: str
    display_name_en: str
    display_name_ko: str
    reason: str

    def prompt_payload(self) -> dict[str, str]:
        return {
            "lecture_id": self.lecture_id,
            "section_pk": self.section_pk,
            "concept_id": self.concept_id,
            "name_en": self.display_name_en,
            "name_ko": self.display_name_ko,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class ComparisonAssessment:
    subquestion_id: str
    scope_type: str
    variation_class: str
    rationale: str
    sides: tuple[tuple[str, tuple[str, ...]], ...]
    analyzer_prompt_version: str
    provider_call_count: int = 0
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost_usd: float | None = None
    request_ids: tuple[str, ...] = ()

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "subquestion_id": self.subquestion_id,
            "scope_type": self.scope_type,
            "variation_class": self.variation_class,
            "rationale": self.rationale,
            "sides": [
                {"side_label": label, "citation_ids": list(citations)}
                for label, citations in self.sides
            ],
            "analyzer_prompt_version": self.analyzer_prompt_version,
        }


@dataclass(frozen=True)
class GroundedContext:
    search_corpus_run_pk: str
    question: str
    lecture_id: str | None
    evidence_items: tuple[GroundedEvidenceItem, ...]
    held_sections: tuple[HeldSection, ...]
    context_hash: str
    query_plan: dict[str, Any] | None = None
    subquestions: tuple[dict[str, Any], ...] = ()
    comparisons: tuple[ComparisonAssessment, ...] = ()

    def prompt_payload(self) -> dict[str, Any]:
        payload = {
            "search_corpus_run_pk": self.search_corpus_run_pk,
            "question": self.question,
            "lecture_filter": self.lecture_id,
            "evidence_items": [x.prompt_payload() for x in self.evidence_items],
            "held_sections": [x.prompt_payload() for x in self.held_sections],
        }
        if self.query_plan is not None:
            payload["query_plan"] = self.query_plan
        if self.subquestions:
            payload["subquestions"] = list(self.subquestions)
        if self.comparisons:
            payload["comparison_assessments"] = [x.prompt_payload() for x in self.comparisons]
        return payload


@dataclass(frozen=True)
class AnswerUnit:
    text: str
    citations: tuple[str, ...]
    subquestion_ids: tuple[str, ...] = ()
    is_comparative: bool = False
    grounding_verdict: str | None = None
    grounding_rationale: str | None = None


@dataclass(frozen=True)
class GroundedQAResult:
    qa_run_pk: str
    search_corpus_run_pk: str
    question: str
    outcome: str
    answer_text: str
    reason: str | None
    answer_units: tuple[AnswerUnit, ...]
    evidence_items: tuple[GroundedEvidenceItem, ...]
    reused: bool
    reused_from_qa_run_pk: str | None
    provider_call_count: int
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
