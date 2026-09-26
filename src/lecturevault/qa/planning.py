from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any

from lecturevault.search.models import SearchResponse


PLAN_VERSION = "stage1331-retrieval-plan-v1"
PLANNER_PROMPT_VERSION = "stage1331-query-planner-v1"
REQUEST_KEY_VERSION = "stage1331-request-key-v1"
EXECUTOR_VERSION = "stage1332-retrieval-executor-v1"
COMPARISON_VERSION = "stage1331-comparison-placeholder-v1"

PLANNER_MODES = ("DETERMINISTIC", "STRUCTURED_MODEL")
SUBQUESTION_KINDS = (
    "DEFINITION",
    "RELATION",
    "COMPARE_CONCEPTS",
    "COMPARE_LECTURES",
    "EVIDENCE_LOOKUP",
    "OVERVIEW",
)
RETRIEVAL_OPERATIONS = (
    "SEARCH_SUBQUESTION",
    "FETCH_SECTION_EVIDENCE",
    "EXPAND_GRAPH",
    "FETCH_RELATION_PROVENANCE",
    "FETCH_ENDPOINT_EVIDENCE",
    "GROUP_BY_LECTURE",
)
RELATION_TYPES = ("PART_OF", "EXAMPLE_OF", "USED_FOR", "EVALUATES", "CONTRASTS_WITH")
MAX_SUBQUESTIONS = 4
MAX_GRAPH_HOPS = 2


class QueryPlanError(ValueError):
    pass


@dataclass(frozen=True)
class SeedAnchor:
    anchor_id: str
    rank: int
    score: float
    lecture_id: str
    lecture_date: str
    graph_run_pk: str
    section_pk: str
    concept_id: str
    knowledge_concept_pk: str | None
    display_name_en: str
    display_name_ko: str
    channel: str
    relation_pks: tuple[str, ...]
    relation_types: tuple[str, ...]

    def prompt_payload(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PlanSubquestion:
    subquestion_id: str
    position: int
    kind: str
    text: str
    anchor_ids: tuple[str, ...]
    operations: tuple[str, ...]
    relation_types: tuple[str, ...]

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "subquestion_id": self.subquestion_id,
            "position": self.position,
            "kind": self.kind,
            "text": self.text,
            "anchor_ids": list(self.anchor_ids),
            "operations": list(self.operations),
            "relation_types": list(self.relation_types),
        }


@dataclass(frozen=True)
class RetrievalPlan:
    plan_version: str
    planner_mode: str
    planner_prompt_version: str
    normalized_question: str
    lecture_filter: str | None
    is_multi_part: bool
    max_graph_hops: int
    subquestions: tuple[PlanSubquestion, ...]

    def prompt_payload(self) -> dict[str, Any]:
        return {
            "plan_version": self.plan_version,
            "planner_mode": self.planner_mode,
            "planner_prompt_version": self.planner_prompt_version,
            "normalized_question": self.normalized_question,
            "lecture_filter": self.lecture_filter,
            "is_multi_part": self.is_multi_part,
            "max_graph_hops": self.max_graph_hops,
            "subquestions": [item.prompt_payload() for item in self.subquestions],
        }


def normalize_question(question: str) -> str:
    return " ".join(question.strip().split())


def build_seed_catalog(response: SearchResponse) -> tuple[SeedAnchor, ...]:
    anchors: list[SeedAnchor] = []
    for index, hit in enumerate(response.hits, start=1):
        rel_pks = tuple(dict.fromkeys(rel.relation_pk for rel in hit.relations))
        rel_types = tuple(dict.fromkeys(rel.relation_type for rel in hit.relations))
        anchors.append(
            SeedAnchor(
                anchor_id=f"S{index:03d}",
                rank=hit.rank,
                score=hit.score,
                lecture_id=hit.lecture_id,
                lecture_date=hit.lecture_date,
                graph_run_pk=hit.graph_run_pk,
                section_pk=hit.section_pk,
                concept_id=hit.concept_id,
                knowledge_concept_pk=hit.knowledge_concept_pk,
                display_name_en=hit.display_name_en,
                display_name_ko=hit.display_name_ko,
                channel=hit.channel,
                relation_pks=rel_pks,
                relation_types=rel_types,
            )
        )
    return tuple(anchors)


_COMPLEX_PATTERNS = (
    r"\bcompare\b",
    r"\bdifference(?:s)?\b",
    r"\bdifferent(?:ly)?\b",
    r"\bversus\b",
    r"\bvs\.?\b",
    r"\bbetween\b",
    r"\bhow (?:is|are|do|does).*(?:connect|relat)",
    r"비교",
    r"차이",
    r"다르게",
    r"어떻게\s*(?:연결|관련)",
    r"각각",
)


def needs_structured_planner(question: str, catalog: tuple[SeedAnchor, ...]) -> bool:
    q = normalize_question(question).lower()
    if not catalog:
        return False
    if any(re.search(pattern, q, re.IGNORECASE) for pattern in _COMPLEX_PATTERNS):
        return True
    lecture_mentions = set(re.findall(r"\bL\d{1,5}\b", question, flags=re.IGNORECASE))
    if len(lecture_mentions) >= 2:
        return True
    # A semicolon or multiple explicit clauses is a conservative multi-part signal.
    if ";" in question or question.count("?") > 1:
        return True
    return False


def _deterministic_relation_types(
    question: str, catalog: tuple[SeedAnchor, ...]
) -> tuple[str, ...]:
    q = normalize_question(question).lower()
    inferred: list[str] = []
    patterns = (
        ("USED_FOR", r"\bused?\s+for\b|\buse(?:d)?\s+to\b|\bpurpose\b|용도|사용|쓰(?:이|는|임|여)"),
        ("PART_OF", r"\bpart\s+of\b|\bcomponent\b|구성\s*요소|일부"),
        ("EXAMPLE_OF", r"\bexample\s+of\b|\bexample\b|예시|사례"),
        ("EVALUATES", r"\bevaluat(?:e|es|ed|ion)\b|평가"),
        ("CONTRASTS_WITH", r"\bcontrast(?:s|ed)?\b|대조"),
    )
    for relation_type, pattern in patterns:
        if re.search(pattern, q, re.IGNORECASE):
            inferred.append(relation_type)
    if inferred:
        return tuple(dict.fromkeys(inferred))

    # For a generic relation question, stay inside relation types already
    # exposed by the provider-free seed catalog instead of inventing one.
    return tuple(
        dict.fromkeys(
            relation_type
            for anchor in catalog[:2]
            for relation_type in anchor.relation_types
            if relation_type in RELATION_TYPES
        )
    )


def _deterministic_kind(question: str) -> str:
    q = normalize_question(question).lower()
    if re.search(r"\bwhat is\b|\bwhat are\b|뭐(?:야|예요|인가)|무엇", q):
        return "DEFINITION"
    if re.search(
        r"\bhow.*(?:connect|relat)|\bused?\s+for\b|\buse(?:d)?\s+to\b|\bpurpose\b|"
        r"관계|연결|관련|용도|사용|쓰(?:이|는|임|여)",
        q,
    ):
        return "RELATION"
    return "EVIDENCE_LOOKUP"


def deterministic_plan(
    *, question: str, lecture_id: str | None, catalog: tuple[SeedAnchor, ...]
) -> RetrievalPlan:
    normalized = normalize_question(question)
    anchor_ids = tuple(item.anchor_id for item in catalog[:2])
    kind = _deterministic_kind(question)
    relation_types = _deterministic_relation_types(question, catalog) if kind == "RELATION" else ()
    graph_relation_requested = bool(anchor_ids) and kind == "RELATION"
    if graph_relation_requested:
        operations = (
            "FETCH_SECTION_EVIDENCE",
            "EXPAND_GRAPH",
            "FETCH_RELATION_PROVENANCE",
            "FETCH_ENDPOINT_EVIDENCE",
        )
        max_graph_hops = 1
    else:
        operations = ("FETCH_SECTION_EVIDENCE",) if anchor_ids else ("SEARCH_SUBQUESTION",)
        max_graph_hops = 0
    return RetrievalPlan(
        plan_version=PLAN_VERSION,
        planner_mode="DETERMINISTIC",
        planner_prompt_version=PLANNER_PROMPT_VERSION,
        normalized_question=normalized,
        lecture_filter=lecture_id,
        is_multi_part=False,
        max_graph_hops=max_graph_hops,
        subquestions=(
            PlanSubquestion(
                subquestion_id="Q001",
                position=1,
                kind=kind,
                text=normalized,
                anchor_ids=anchor_ids,
                operations=operations,
                relation_types=relation_types,
            ),
        ),
    )


def planner_input_payload(
    *, question: str, lecture_id: str | None, catalog: tuple[SeedAnchor, ...]
) -> dict[str, Any]:
    return {
        "question": normalize_question(question),
        "lecture_filter": lecture_id,
        "seed_anchor_catalog": [item.prompt_payload() for item in catalog],
        "allowed_subquestion_kinds": list(SUBQUESTION_KINDS),
        "allowed_operations": list(RETRIEVAL_OPERATIONS),
        "allowed_relation_types": list(RELATION_TYPES),
        "constraints": {
            "max_subquestions": MAX_SUBQUESTIONS,
            "max_graph_hops": MAX_GRAPH_HOPS,
            "anchor_ids_must_come_from_seed_catalog": True,
            "planner_text_is_non_evidentiary": True,
        },
    }


def validate_structured_plan(
    payload: dict[str, Any], *, question: str, lecture_id: str | None,
    catalog: tuple[SeedAnchor, ...],
) -> RetrievalPlan:
    if not isinstance(payload, dict):
        raise QueryPlanError("Planner output must be an object")
    allowed_keys = {"is_multi_part", "max_graph_hops", "subquestions"}
    if set(payload) != allowed_keys:
        raise QueryPlanError("Planner output contains missing or unsupported top-level fields")

    is_multi_part = payload.get("is_multi_part")
    max_hops = payload.get("max_graph_hops")
    raw_subquestions = payload.get("subquestions")
    if not isinstance(is_multi_part, bool):
        raise QueryPlanError("is_multi_part must be boolean")
    if not isinstance(max_hops, int) or isinstance(max_hops, bool) or not (0 <= max_hops <= MAX_GRAPH_HOPS):
        raise QueryPlanError(f"max_graph_hops must be an integer between 0 and {MAX_GRAPH_HOPS}")
    if not isinstance(raw_subquestions, list) or not 1 <= len(raw_subquestions) <= MAX_SUBQUESTIONS:
        raise QueryPlanError(f"subquestions must contain between 1 and {MAX_SUBQUESTIONS} items")

    anchors_by_id = {item.anchor_id: item for item in catalog}
    subquestions: list[PlanSubquestion] = []
    for position, raw in enumerate(raw_subquestions, start=1):
        if not isinstance(raw, dict):
            raise QueryPlanError("Each planner subquestion must be an object")
        expected = {"kind", "text", "anchor_ids", "operations", "relation_types"}
        if set(raw) != expected:
            raise QueryPlanError("Planner subquestion contains missing or unsupported fields")
        kind = str(raw.get("kind", "")).strip().upper()
        text = str(raw.get("text", "")).strip()
        if kind not in SUBQUESTION_KINDS:
            raise QueryPlanError(f"Unsupported subquestion kind: {kind or '<blank>'}")
        if not text:
            raise QueryPlanError("Planner subquestion text must not be blank")

        raw_anchors = raw.get("anchor_ids")
        raw_operations = raw.get("operations")
        raw_relations = raw.get("relation_types")
        if not isinstance(raw_anchors, list) or not isinstance(raw_operations, list) or not isinstance(raw_relations, list):
            raise QueryPlanError("anchor_ids, operations, and relation_types must be arrays")
        anchor_ids = tuple(dict.fromkeys(str(x).strip() for x in raw_anchors if str(x).strip()))
        operations = tuple(dict.fromkeys(str(x).strip().upper() for x in raw_operations if str(x).strip()))
        relation_types = tuple(dict.fromkeys(str(x).strip().upper() for x in raw_relations if str(x).strip()))

        # Canonicalize graph-relation plans before enforcing graph invariants.
        # A structured planner may correctly request relation provenance or endpoint
        # evidence while omitting the explicit EXPAND_GRAPH step. Those operations
        # have no relation/endpoint inputs without traversal, so inject traversal
        # deterministically rather than silently producing an empty provenance set.
        graph_relation_requested = (
            kind == "RELATION"
            or bool(relation_types)
            or any(
                op in {"FETCH_RELATION_PROVENANCE", "FETCH_ENDPOINT_EVIDENCE"}
                for op in operations
            )
        )
        if graph_relation_requested and "EXPAND_GRAPH" not in operations:
            op_list = list(operations)
            insertion_candidates = [
                op_list.index(op)
                for op in ("FETCH_RELATION_PROVENANCE", "FETCH_ENDPOINT_EVIDENCE")
                if op in op_list
            ]
            insert_at = min(insertion_candidates) if insertion_candidates else len(op_list)
            op_list.insert(insert_at, "EXPAND_GRAPH")
            operations = tuple(op_list)

        unknown_anchors = [x for x in anchor_ids if x not in anchors_by_id]
        if unknown_anchors:
            raise QueryPlanError(f"Planner selected unknown seed anchor ID: {unknown_anchors[0]}")
        if any(x not in RETRIEVAL_OPERATIONS for x in operations):
            bad = next(x for x in operations if x not in RETRIEVAL_OPERATIONS)
            raise QueryPlanError(f"Planner selected unsupported retrieval operation: {bad}")
        if any(x not in RELATION_TYPES for x in relation_types):
            bad = next(x for x in relation_types if x not in RELATION_TYPES)
            raise QueryPlanError(f"Planner selected unsupported relation type: {bad}")
        if not operations:
            raise QueryPlanError("Each planner subquestion requires at least one retrieval operation")
        if not anchor_ids and "SEARCH_SUBQUESTION" not in operations:
            raise QueryPlanError("A subquestion without a seed anchor must use SEARCH_SUBQUESTION")
        if any(op in {"EXPAND_GRAPH", "FETCH_RELATION_PROVENANCE", "FETCH_ENDPOINT_EVIDENCE"} for op in operations) and max_hops == 0:
            raise QueryPlanError("Graph retrieval operations require max_graph_hops > 0")
        if lecture_id is not None:
            if any(anchors_by_id[x].lecture_id != lecture_id for x in anchor_ids):
                raise QueryPlanError("Planner broadened the explicit lecture filter")

        subquestions.append(
            PlanSubquestion(
                subquestion_id=f"Q{position:03d}",
                position=position,
                kind=kind,
                text=text,
                anchor_ids=anchor_ids,
                operations=operations,
                relation_types=relation_types,
            )
        )

    if is_multi_part is False and len(subquestions) > 1:
        raise QueryPlanError("Multiple subquestions require is_multi_part=true")
    return RetrievalPlan(
        plan_version=PLAN_VERSION,
        planner_mode="STRUCTURED_MODEL",
        planner_prompt_version=PLANNER_PROMPT_VERSION,
        normalized_question=normalize_question(question),
        lecture_filter=lecture_id,
        is_multi_part=is_multi_part,
        max_graph_hops=max_hops,
        subquestions=tuple(subquestions),
    )
