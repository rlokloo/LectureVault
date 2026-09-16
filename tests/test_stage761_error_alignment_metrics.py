from __future__ import annotations

from lecturevault.evaluation.metrics import (
    ERROR_ALIGNMENT_VERSION,
    ERROR_TAXONOMY_VERSION,
    classify_word_error,
    text_error_metrics,
    word_error_alignment,
)


def test_stage761_versions_are_explicit():
    assert ERROR_ALIGNMENT_VERSION == "stage761-error-alignment-v1"
    assert ERROR_TAXONOMY_VERSION == "stage761-error-taxonomy-v1"


def test_stage761_substitution_alignment_uses_reference_to_hypothesis_names():
    errors = word_error_alignment("use AAPL data", "use ADL data")
    assert len(errors) == 1
    error = errors[0]
    assert error.edit_type == "SUBSTITUTION"
    assert error.reference_text == "AAPL"
    assert error.hypothesis_text == "ADL"
    assert error.reference_token_index == 1
    assert error.hypothesis_token_index == 1


def test_stage761_insertion_alignment_marks_extra_hypothesis_token():
    errors = word_error_alignment("use stock data", "use Apple stock data")
    assert [(item.edit_type, item.reference_text, item.hypothesis_text) for item in errors] == [
        ("INSERTION", "", "Apple")
    ]


def test_stage761_deletion_alignment_marks_missing_reference_token():
    errors = word_error_alignment("use Apple stock data", "use stock data")
    assert [(item.edit_type, item.reference_text, item.hypothesis_text) for item in errors] == [
        ("DELETION", "Apple", "")
    ]


def test_stage761_alignment_count_matches_word_edit_distance():
    reference = "A B C D"
    hypothesis = "A X C extra D"
    errors = word_error_alignment(reference, hypothesis)
    assert len(errors) == text_error_metrics(reference, hypothesis).word_errors


def test_stage761_code_identifier_like_taxonomy_is_heuristic():
    error = word_error_alignment("AAPL", "ADL")[0]
    taxonomy = classify_word_error(
        error,
        reference_text="AAPL",
        hypothesis_text="ADL",
    )
    assert taxonomy.label == "CODE_IDENTIFIER_LIKE"
    assert taxonomy.reason == "surface_shape_heuristic"


def test_stage761_human_technical_label_has_priority_over_code_shape():
    error = word_error_alignment("MSE", "MSC")[0]
    taxonomy = classify_word_error(
        error,
        reference_text="MSE",
        hypothesis_text="MSC",
        technical_terms=["MSE"],
    )
    assert taxonomy.label == "TECHNICAL_TERM"
    assert taxonomy.reason == "human_labeled_term:mse"


def test_stage761_number_taxonomy_is_separate_from_general_text():
    error = word_error_alignment("2025", "2024")[0]
    taxonomy = classify_word_error(
        error,
        reference_text="2025",
        hypothesis_text="2024",
    )
    assert taxonomy.label == "NUMBER"


def test_stage761_general_text_taxonomy_does_not_invent_semantics():
    error = word_error_alignment("visitor", "visitors")[0]
    taxonomy = classify_word_error(
        error,
        reference_text="visitor",
        hypothesis_text="visitors",
    )
    assert taxonomy.label == "GENERAL_TEXT"
    assert taxonomy.reason == "no_human_technical_label_or_code_like_shape"


def test_stage761_repeated_insertions_keep_distinct_alignment_rows():
    errors = word_error_alignment("A B", "A x y B")
    assert [item.edit_type for item in errors] == ["INSERTION", "INSERTION"]
    assert [item.hypothesis_text for item in errors] == ["x", "y"]
    assert all(item.reference_boundary_index == 1 for item in errors)
