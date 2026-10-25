from types import SimpleNamespace

import pytest

from lecturevault.search.retrieval import (
    _effective_claim_overrides_for_resolution,
)


def make_repository(
    *,
    previous_state="HUMAN_APPROVED",
    current_state="REJECTED",
    previous_text="Verified binary model claim.",
    current_text="Unverified occupied rooms claim.",
    current_action="REVISE_CLAIM_TO_EVIDENCE",
    status="COMPLETED",
):
    def decision(pk, state, action="REVISE_CLAIM_TO_EVIDENCE"):
        return SimpleNamespace(
            resolution_pk=pk,
            approval_state=state,
            action=action,
        )

    def override(pk, text, override_pk):
        return SimpleNamespace(
            resolution_pk=pk,
            override_pk=override_pk,
            original_target_pk="claim_1",
            replacement_text=text,
        )

    resolutions = {
        "previous": [
            decision("resolution_old", previous_state)
        ],
        "current": [
            decision(
                "resolution_new",
                current_state,
                current_action,
            )
        ],
    }

    overrides = {
        "previous": [
            override(
                "resolution_old",
                previous_text,
                "override_old",
            )
        ],
        "current": [
            override(
                "resolution_new",
                current_text,
                "override_new",
            )
        ],
    }

    return SimpleNamespace(
        get_verification_resolution_run=lambda pk: (
            SimpleNamespace(
                status=status,
                source_note_run_pk="note_previous",
            )
        ),
        list_completed_resolution_ancestors=lambda **kwargs: [
            SimpleNamespace(resolution_run_pk="previous")
        ],
        list_verification_resolutions=lambda pk: resolutions[pk],
        list_verification_resolution_overrides=lambda pk: overrides[pk],
    )


def effective(repo):
    return _effective_claim_overrides_for_resolution(
        repo, "current"
    )


def test_inherited_override_preserves_text_and_provenance():
    result = effective(make_repository())

    assert result["claim_1"] == (
        "override_old",
        "Verified binary model claim.",
    )


def test_latest_approved_override_wins():
    repo = make_repository(
        current_state="HUMAN_APPROVED",
        current_text="New verified revision.",
    )

    assert effective(repo)["claim_1"] == (
        "override_new",
        "New verified revision.",
    )


@pytest.mark.parametrize(
    "state",
    ["REJECTED", "AUTO_PROPOSED"],
)
def test_unapproved_revision_does_not_override_ancestor(state):
    repo = make_repository(current_state=state)

    assert effective(repo)["claim_1"] == (
        "override_old",
        "Verified binary model claim.",
    )


def test_applied_ancestor_is_inherited():
    repo = make_repository(previous_state="APPLIED")

    assert effective(repo)["claim_1"][0] == "override_old"


def test_empty_new_revision_does_not_erase_prior_revision():
    repo = make_repository(
        current_state="HUMAN_APPROVED",
        current_text="",
    )

    assert effective(repo)["claim_1"] == (
        "override_old",
        "Verified binary model claim.",
    )


def test_unrelated_resolution_action_is_ignored():
    repo = make_repository(
        current_state="HUMAN_APPROVED",
        current_action="KEEP_HOLD",
    )

    assert effective(repo)["claim_1"][0] == "override_old"


def test_incomplete_resolution_is_rejected():
    repo = make_repository(status="IN_REVIEW")

    with pytest.raises(
        RuntimeError,
        match="Invalid corpus resolution",
    ):
        effective(repo)
