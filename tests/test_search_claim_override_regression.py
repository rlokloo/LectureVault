from types import SimpleNamespace

import pytest

from lecturevault.search.retrieval import (
    _effective_claim_text_for_resolution,
)


def make_repository(
    *,
    current_state="HUMAN_APPROVED",
    current_text="latest",
    ancestor_state="HUMAN_APPROVED",
    current_status="COMPLETED",
):
    def decision(pk, state, action="REVISE_CLAIM_TO_EVIDENCE"):
        return SimpleNamespace(
            resolution_pk=pk,
            approval_state=state,
            action=action,
        )

    def override(pk, text):
        return SimpleNamespace(
            resolution_pk=pk,
            override_pk=f"override_{pk}",
            original_target_pk="claim_1",
            replacement_text=text,
        )

    decisions = {
        "ancestor": [decision("old", ancestor_state)],
        "current": [decision("new", current_state)],
    }
    overrides = {
        "ancestor": [override("old", "inherited")],
        "current": [override("new", current_text)],
    }

    return SimpleNamespace(
        get_verification_resolution_run=lambda pk: SimpleNamespace(
            status=current_status,
            source_note_run_pk="note_ancestor",
        ),
        list_completed_resolution_ancestors=lambda **kwargs: [
            SimpleNamespace(resolution_run_pk="ancestor")
        ],
        list_verification_resolutions=lambda pk: decisions[pk],
        list_verification_resolution_overrides=lambda pk: overrides[pk],
    )


def test_latest_approved_override_wins():
    repo = make_repository()

    effective = _effective_claim_text_for_resolution(
        repo, "current"
    )

    assert effective["claim_1"] == "latest"


@pytest.mark.parametrize(
    "state",
    ["REJECTED", "AUTO_PROPOSED"],
)
def test_unapproved_override_does_not_replace_inherited(state):
    repo = make_repository(current_state=state)

    effective = _effective_claim_text_for_resolution(
        repo, "current"
    )

    assert effective["claim_1"] == "inherited"


def test_applied_ancestor_is_inherited():
    repo = make_repository(
        ancestor_state="APPLIED",
        current_state="REJECTED",
    )

    effective = _effective_claim_text_for_resolution(
        repo, "current"
    )

    assert effective["claim_1"] == "inherited"


def test_empty_override_does_not_erase_prior_revision():
    repo = make_repository(current_text="")

    effective = _effective_claim_text_for_resolution(
        repo, "current"
    )

    assert effective["claim_1"] == "inherited"


def test_incomplete_resolution_is_rejected():
    repo = make_repository(current_status="IN_REVIEW")

    with pytest.raises(RuntimeError, match="Invalid corpus resolution"):
        _effective_claim_text_for_resolution(repo, "current")


def test_missing_resolution_is_rejected():
    repo = make_repository()
    repo.get_verification_resolution_run = lambda pk: None

    with pytest.raises(RuntimeError, match="Invalid corpus resolution"):
        _effective_claim_text_for_resolution(repo, "current")
