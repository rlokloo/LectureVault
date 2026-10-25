from types import SimpleNamespace

import pytest

import lecturevault.knowledge_graph as kg


@pytest.fixture
def graph_inputs(monkeypatch):
    # Test evidence membership independently of endpoint semantics.
    monkeypatch.setattr(
        kg,
        "_endpoint_semantics_allow",
        lambda **kwargs: True,
    )

    concepts = tuple(
        SimpleNamespace(alias=f"C{i}", section_pk=f"S{i}")
        for i in range(1, 4)
    )

    claims = tuple(
        SimpleNamespace(alias=f"E{i}", concept_alias=f"C{i}")
        for i in range(1, 4)
    )

    relation_type = next(iter(kg.RELATION_TYPES))

    def relation(evidence, rationale="test relation"):
        return {
            "source_id": "C1",
            "target_id": "C2",
            "relation_type": relation_type,
            "evidence_claim_ids": evidence,
            "rationale": rationale,
        }

    def validate(relations):
        return kg.validate_relation_payload(
            {"relations": relations},
            concepts=concepts,
            claims=claims,
            max_relations=10,
        )

    return relation, validate


def test_invalid_relation_does_not_discard_valid_relation(
    graph_inputs, caplog
):
    relation, validate = graph_inputs

    invalid = relation(["E3"], "invalid")
    valid = relation(["E1"], "valid")

    expected = validate([valid])

    with caplog.at_level("WARNING"):
        result = validate([invalid, valid])

    assert len(result) == 1
    assert result == expected
    assert "Rejected ungrounded concept relation" in caplog.text
    assert "E3" in caplog.text


def test_mixed_valid_and_invalid_evidence_rejects_whole_edge(
    graph_inputs
):
    relation, validate = graph_inputs

    result = validate([
        relation(["E1", "E3"], "mixed evidence")
    ])

    assert result == ()


def test_unknown_evidence_alias_still_fails(graph_inputs):
    relation, validate = graph_inputs

    with pytest.raises(
        kg.ConceptGraphError,
        match="Unknown evidence claim alias",
    ):
        validate([
            relation(["NONEXISTENT_EVIDENCE"])
        ])
