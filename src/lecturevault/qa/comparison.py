from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from .backend import BackendCall
from .models import ComparisonAssessment, GroundedContext, GroundedEvidenceItem
from .planning import PlanSubquestion, RetrievalPlan, SeedAnchor


COMPARISON_PROMPT_VERSION = "stage1333-comparison-analyzer-v1"
COMPARISON_VERSION = "stage1333-comparison-v1"
VARIATION_CLASSES = (
    "NO_MATERIAL_DIFFERENCE",
    "COMPATIBLE_VARIATION",
    "DIFFERENT_EMPHASIS",
    "UNRESOLVED_CONFLICT",
)


@dataclass(frozen=True)
class ComparisonRequest:
    subquestion_id: str
    scope_type: str
    question: str
    sides: tuple[tuple[str, tuple[GroundedEvidenceItem, ...]], ...]

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "subquestion_id": self.subquestion_id,
            "scope_type": self.scope_type,
            "question": self.question,
            "sides": [
                {
                    "side_label": label,
                    "evidence_items": [item.prompt_payload() for item in items],
                }
                for label, items in self.sides
            ],
            "comparison_contract": {
                "comparison_prompt_version": COMPARISON_PROMPT_VERSION,
                "allowed_variation_classes": list(VARIATION_CLASSES),
                "outside_knowledge_allowed": False,
                "every_side_requires_evidence": True,
            },
        }


def _anchor_sections(
    subquestion: PlanSubquestion,
    catalog: tuple[SeedAnchor, ...],
) -> tuple[SeedAnchor, ...]:
    by_id = {anchor.anchor_id: anchor for anchor in catalog}
    return tuple(by_id[anchor_id] for anchor_id in subquestion.anchor_ids if anchor_id in by_id)


def _dedupe_items(items: list[GroundedEvidenceItem]) -> tuple[GroundedEvidenceItem, ...]:
    by_citation: dict[str, GroundedEvidenceItem] = {}
    for item in items:
        by_citation.setdefault(item.citation_id, item)
    return tuple(by_citation[key] for key in sorted(by_citation))


def build_comparison_requests(
    *,
    plan: RetrievalPlan,
    catalog: tuple[SeedAnchor, ...],
    context: GroundedContext,
) -> tuple[ComparisonRequest, ...]:
    requests: list[ComparisonRequest] = []
    for subquestion in plan.subquestions:
        if subquestion.kind not in {"COMPARE_LECTURES", "COMPARE_CONCEPTS"}:
            continue
        anchors = _anchor_sections(subquestion, catalog)
        if len(anchors) < 2:
            continue
        selected_sections = {(a.graph_run_pk, a.section_pk) for a in anchors}
        candidate_items = [
            item for item in context.evidence_items
            if (item.graph_run_pk, item.section_pk) in selected_sections
        ]
        grouped: dict[str, list[GroundedEvidenceItem]] = {}
        if subquestion.kind == "COMPARE_LECTURES":
            for item in candidate_items:
                grouped.setdefault(item.lecture_id, []).append(item)
            scope_type = "LECTURE"
        else:
            for item in candidate_items:
                grouped.setdefault(item.concept_id, []).append(item)
            scope_type = "CONCEPT"
        sides = tuple(
            (label, _dedupe_items(items))
            for label, items in sorted(grouped.items())
            if items
        )
        if len(sides) < 2:
            continue
        requests.append(
            ComparisonRequest(
                subquestion_id=subquestion.subquestion_id,
                scope_type=scope_type,
                question=subquestion.text,
                sides=sides,
            )
        )
    return tuple(requests)


def validate_comparison_call(
    *, request: ComparisonRequest, call: "BackendCall",
) -> ComparisonAssessment:
    from .backend import GroundedQAError

    payload = call.payload
    if not isinstance(payload, dict):
        raise GroundedQAError("Comparison analyzer payload must be an object")
    if set(payload) != {"variation_class", "rationale", "sides"}:
        raise GroundedQAError("Comparison analyzer returned missing or unsupported fields")
    variation_class = str(payload.get("variation_class", "")).strip().upper()
    rationale = str(payload.get("rationale", "")).strip()
    raw_sides = payload.get("sides")
    if variation_class not in VARIATION_CLASSES:
        raise GroundedQAError(f"Unsupported comparison variation class: {variation_class or '<blank>'}")
    if not rationale:
        raise GroundedQAError("Comparison analyzer requires a rationale")
    if not isinstance(raw_sides, list):
        raise GroundedQAError("Comparison analyzer sides must be an array")

    allowed_by_side = {
        label: {item.citation_id for item in items}
        for label, items in request.sides
    }
    returned: dict[str, tuple[str, ...]] = {}
    for raw in raw_sides:
        if not isinstance(raw, dict) or set(raw) != {"side_label", "citation_ids"}:
            raise GroundedQAError("Comparison analyzer side has invalid fields")
        label = str(raw.get("side_label", "")).strip()
        citations = raw.get("citation_ids")
        if label not in allowed_by_side or label in returned:
            raise GroundedQAError(f"Comparison analyzer returned an unknown or duplicate side: {label or '<blank>'}")
        if not isinstance(citations, list):
            raise GroundedQAError("Comparison analyzer citation_ids must be an array")
        ids = tuple(dict.fromkeys(str(value).strip() for value in citations if str(value).strip()))
        if not ids:
            raise GroundedQAError(f"Comparison analyzer side has no citations: {label}")
        if any(citation_id not in allowed_by_side[label] for citation_id in ids):
            raise GroundedQAError(f"Comparison analyzer cited evidence outside side {label}")
        returned[label] = ids
    if set(returned) != set(allowed_by_side):
        missing = sorted(set(allowed_by_side) - set(returned))
        raise GroundedQAError(f"Comparison analyzer omitted required side(s): {', '.join(missing)}")

    return ComparisonAssessment(
        subquestion_id=request.subquestion_id,
        scope_type=request.scope_type,
        variation_class=variation_class,
        rationale=rationale,
        sides=tuple((label, returned[label]) for label, _ in request.sides),
        analyzer_prompt_version=COMPARISON_PROMPT_VERSION,
        provider_call_count=call.provider_call_count,
        input_tokens=call.input_tokens,
        output_tokens=call.output_tokens,
        estimated_cost_usd=call.estimated_cost_usd,
        request_ids=call.request_ids,
    )
