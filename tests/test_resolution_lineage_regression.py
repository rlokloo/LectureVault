import sqlite3
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

import lecturevault.db.repository as repository_module
from lecturevault.db.repository import LectureVaultRepository
from lecturevault.verification.resolution import TargetedResolutionReverifier


def test_completed_resolution_ancestors_oldest_first(tmp_path, monkeypatch):
    db_path = tmp_path / "lineage.sqlite3"

    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            CREATE TABLE verification_resolution_runs (
                resolution_run_pk TEXT,
                source_note_run_pk TEXT,
                resolved_note_run_pk TEXT,
                status TEXT
            )
        """)
        conn.executemany(
            "INSERT INTO verification_resolution_runs VALUES (?, ?, ?, ?)",
            [
                ("first", "note_original", "note_first", "COMPLETED"),
                ("second", "note_first", "note_second", "COMPLETED"),
            ],
        )

    def open_test_connection(path):
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        return conn

    monkeypatch.setattr(
        repository_module, "open_connection", open_test_connection
    )
    monkeypatch.setattr(
        repository_module,
        "_row_to_verification_resolution_run",
        lambda row: SimpleNamespace(
            resolution_run_pk=row["resolution_run_pk"]
        ),
    )

    repo = SimpleNamespace(db_path=db_path)

    ancestors = LectureVaultRepository.list_completed_resolution_ancestors(
        repo, source_note_run_pk="note_second"
    )

    assert [r.resolution_run_pk for r in ancestors] == [
        "first",
        "second",
    ]


@dataclass(frozen=True)
class FakeClaim:
    claim_pk: str
    claim_text: str

    def prompt_payload(self):
        return {
            "claim_pk": self.claim_pk,
            "claim_text": self.claim_text,
        }


@dataclass(frozen=True)
class FakeConcept:
    claims: tuple
    snapshot_sha256: str = "original_snapshot"

    def prompt_payload(self):
        return {
            "claims": [c.prompt_payload() for c in self.claims]
        }


@pytest.mark.parametrize(
    "current_state,current_text,expected",
    [
        (None, None, "inherited revision"),
        ("HUMAN_APPROVED", "newer revision", "newer revision"),
        ("REJECTED", "rejected revision", "inherited revision"),
    ],
)
def test_claim_override_lineage_and_precedence(
    current_state, current_text, expected
):
    def resolution(pk, state):
        return SimpleNamespace(
            resolution_pk=pk,
            approval_state=state,
            action="REVISE_CLAIM_TO_EVIDENCE",
        )

    def override(pk, text):
        return SimpleNamespace(
            resolution_pk=pk,
            original_target_pk="claim_1",
            replacement_text=text,
        )

    resolutions = {
        "first": [resolution("resolution_first", "HUMAN_APPROVED")],
        "current": (
            [resolution("resolution_current", current_state)]
            if current_state else []
        ),
    }

    overrides = {
        "first": [override("resolution_first", "inherited revision")],
        "current": (
            [override("resolution_current", current_text)]
            if current_text else []
        ),
    }

    repo = SimpleNamespace(
        get_verification_resolution_run=lambda pk: SimpleNamespace(
            source_note_run_pk="note_first"
        ),
        list_completed_resolution_ancestors=lambda **kwargs: [
            SimpleNamespace(resolution_run_pk="first")
        ],
        list_verification_resolutions=lambda pk: resolutions[pk],
        list_verification_resolution_overrides=lambda pk: overrides[pk],
    )

    original = FakeConcept(
        claims=(FakeClaim("claim_1", "original claim"),)
    )

    result = TargetedResolutionReverifier._apply_claim_overrides(
        SimpleNamespace(repository=repo),
        (original,),
        "current",
    )

    assert result[0].claims[0].claim_text == expected
    assert result[0].snapshot_sha256 != original.snapshot_sha256
    assert original.claims[0].claim_text == "original claim"
