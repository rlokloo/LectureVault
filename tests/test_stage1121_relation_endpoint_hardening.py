from __future__ import annotations

from lecturevault.knowledge_graph import (
    GraphClaimInput,
    GraphConceptInput,
    GRAPH_CONTRACT_VERSION,
    GRAPH_EXTRACTOR_VERSION,
    GRAPH_PROMPT_VERSION,
    validate_relation_payload,
)


def _concept(alias: str, name: str) -> GraphConceptInput:
    return GraphConceptInput(
        alias=alias,
        section_pk=f"section_{alias}",
        concept_pk=f"concept_{alias}",
        concept_id=f"CID_{alias}",
        canonical_name_en=name,
        canonical_name_ko=name,
        knowledge_concept_pk=f"knowledge_{alias}",
    )


def _claim(alias: str, concept_alias: str, text: str) -> GraphClaimInput:
    return GraphClaimInput(
        alias=alias,
        claim_pk=f"claim_{alias}",
        claim_id=alias,
        claim_text=text,
        concept_alias=concept_alias,
        evidence_pks=(f"evidence_{alias}",),
        evidence_excerpts=(text,),
    )


def test_stage1121_comparison_topic_source_is_dropped_from_contrasts_with():
    concepts = (
        _concept("K001", "Quadratic and Linear Model Comparison"),
        _concept("K002", "Linear Trend Model"),
    )
    claims = (
        _claim("C001", "K001", "The quadratic model is more precise compared to the linear trend model."),
    )
    payload = {
        "relations": [
            {
                "source_id": "K001",
                "relation_type": "CONTRASTS_WITH",
                "target_id": "K002",
                "evidence_claim_ids": ["C001"],
                "rationale": "The lecture compares the quadratic and linear trend models.",
            }
        ]
    }
    assert validate_relation_payload(payload, concepts=concepts, claims=claims, max_relations=10) == ()


def test_stage1121_comparison_topic_target_is_dropped_from_contrasts_with():
    concepts = (
        _concept("K001", "Linear Trend Model"),
        _concept("K002", "Linear vs Quadratic Comparison"),
    )
    claims = (
        _claim("C001", "K002", "The quadratic model is more precise compared to the linear trend model."),
    )
    payload = {
        "relations": [
            {
                "source_id": "K001",
                "relation_type": "CONTRASTS_WITH",
                "target_id": "K002",
                "evidence_claim_ids": ["C001"],
                "rationale": "The lecture compares the linear and quadratic models.",
            }
        ]
    }
    assert validate_relation_payload(payload, concepts=concepts, claims=claims, max_relations=10) == ()


def test_stage1121_actual_comparison_operands_are_kept():
    concepts = (
        _concept("K001", "Quadratic Model"),
        _concept("K002", "Linear Trend Model"),
    )
    claims = (
        _claim("C001", "K001", "The quadratic model is more precise compared to the linear trend model."),
    )
    payload = {
        "relations": [
            {
                "source_id": "K001",
                "relation_type": "CONTRASTS_WITH",
                "target_id": "K002",
                "evidence_claim_ids": ["C001"],
                "rationale": "The lecture directly compares the two models.",
            }
        ]
    }
    result = validate_relation_payload(payload, concepts=concepts, claims=claims, max_relations=10)
    assert len(result) == 1
    assert result[0].source_alias == "K001"
    assert result[0].target_alias == "K002"


def test_stage1121_example_nodes_are_not_blanket_filtered():
    concepts = (
        _concept("K001", "Depression Prediction Example"),
        _concept("K002", "Time Series Forecasting"),
    )
    claims = (
        _claim("C001", "K001", "Depression prediction is presented as an example of time-series forecasting."),
    )
    payload = {
        "relations": [
            {
                "source_id": "K001",
                "relation_type": "EXAMPLE_OF",
                "target_id": "K002",
                "evidence_claim_ids": ["C001"],
                "rationale": "The lecture presents depression prediction as an example.",
            }
        ]
    }
    result = validate_relation_payload(payload, concepts=concepts, claims=claims, max_relations=10)
    assert len(result) == 1
    assert result[0].relation_type == "EXAMPLE_OF"


def test_stage1121_versions_frozen():
    assert GRAPH_CONTRACT_VERSION == "stage1121-concept-knowledge-graph-v2"
    assert GRAPH_EXTRACTOR_VERSION == "stage1121-grounded-relations-v2"
    assert GRAPH_PROMPT_VERSION == "stage1121-grounded-relations-v2"
