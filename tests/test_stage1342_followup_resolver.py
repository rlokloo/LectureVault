from __future__ import annotations

import importlib.util
from datetime import date
import json
from pathlib import Path
import sqlite3

import pytest

from lecturevault.qa.backend import BackendCall
from lecturevault.qa.conversation import (
    ConversationalQAService,
    FOLLOWUP_RESOLVER_VERSION,
    MAX_CONTEXT_TURNS,
    QASessionStore,
)


def _load(name: str, filename: str):
    path = Path(__file__).with_name(filename)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


_stage1341 = _load("_stage1342_stage1341_fixture", "test_stage1341_session_foundation.py")
_stage131 = _stage1341._stage131
_qa_config = _stage1341._qa_config
FakeQABackend = _stage1341.FakeQABackend


class FollowupBackend(FakeQABackend):
    def __init__(self, payloads=()):
        super().__init__()
        self.followup_payloads = list(payloads)
        self.resolve_calls = 0
        self.resolve_inputs = []

    def resolve_followup(self, *, current_message, prior_turns, allowed_lecture_ids):
        self.resolve_calls += 1
        self.resolve_inputs.append({
            "current_message": current_message,
            "prior_turns": prior_turns,
            "allowed_lecture_ids": allowed_lecture_ids,
        })
        if not self.followup_payloads:
            raise AssertionError("Unexpected follow-up resolver call")
        payload = self.followup_payloads.pop(0)
        return BackendCall(
            payload=payload,
            provider_call_count=1,
            input_tokens=40,
            output_tokens=20,
            estimated_cost_usd=0.0005,
            request_ids=(f"resolve-{self.resolve_calls}",),
            latency_ms=1,
        )


def _resolved_payload(*, turn_number=1, question="What is stationarity?", role="CONCEPT_REFERENT", referent="stationarity"):
    return {
        "status": "RESOLVED",
        "resolved_question": question,
        "rationale": "The current follow-up refers to the prior topic.",
        "clarification_question": None,
        "context_refs": [
            {
                "source_turn_number": turn_number,
                "context_role": role,
                "referent": referent,
            }
        ],
    }


def _unresolved_payload(*, turn_number=1):
    return {
        "status": "UNRESOLVED",
        "resolved_question": None,
        "rationale": "The pronoun does not identify a recoverable operation.",
        "clarification_question": "Which earlier concept do you want to ask about?",
        "context_refs": [
            {
                "source_turn_number": turn_number,
                "context_role": "USER_MESSAGE",
                "referent": "ambiguous prior topic",
            }
        ],
    }


def _service(tmp_path: Path, backend: FollowupBackend):
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    service = ConversationalQAService(repository=repo, config=_qa_config(), backend=backend)
    session = service.start_session(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        default_lecture_id=lecture.lecture_id,
    )
    return repo, lecture, corpus, service, session


def test_stage1342_explicit_standalone_question_stays_direct_without_resolver_call(tmp_path: Path):
    backend = FollowupBackend()
    _, _, _, service, session = _service(tmp_path, backend)
    result = service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    assert result.resolution.resolution_mode == "DIRECT"
    assert result.resolution.resolved_question == "What is stationarity?"
    assert result.resolution.provider_call_count == 0
    assert backend.resolve_calls == 0
    assert result.qa_result is not None and result.qa_result.outcome == "ANSWERED"
    assert service.store.list_context_refs(result.turn.qa_turn_pk) == ()


def test_stage1342_contextual_followup_uses_prior_question_metadata_only_and_reuses_grounded_answer(tmp_path: Path):
    backend = FollowupBackend([_resolved_payload()])
    _, _, _, service, session = _service(tmp_path, backend)
    first = service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    second = service.ask(qa_session_pk=session.qa_session_pk, message="What about that?")

    assert second.resolution.resolution_mode == "CONTEXT_RESOLVED"
    assert second.resolution.resolver_version == FOLLOWUP_RESOLVER_VERSION
    assert second.resolution.resolved_question == "What is stationarity?"
    assert second.resolution.provider_call_count == 1
    assert second.qa_result is not None and second.qa_result.reused is True
    assert second.qa_result.reused_from_qa_run_pk == first.qa_result.qa_run_pk
    assert second.qa_result.provider_call_count == 0
    assert backend.resolve_calls == 1

    resolver_input = backend.resolve_inputs[0]
    assert resolver_input["prior_turns"] == ({
        "turn_number": 1,
        "user_message": "What is stationarity?",
        "resolved_question": "What is stationarity?",
        "lecture_id": first.turn.lecture_id,
    },)
    assert "answer" not in json.dumps(resolver_input, ensure_ascii=False).lower()
    snapshot = json.loads(second.resolution.context_snapshot_json)
    assert snapshot["answer_text_included"] is False
    assert snapshot["citation_text_included"] is False
    refs = service.store.list_context_refs(second.turn.qa_turn_pk)
    assert len(refs) == 1
    assert refs[0].source_turn_pk == first.turn.qa_turn_pk
    assert refs[0].context_role == "CONCEPT_REFERENT"
    assert json.loads(refs[0].referent_json)["text"] == "stationarity"


def test_stage1342_ambiguous_followup_is_persisted_as_unresolved_without_grounded_qa_run(tmp_path: Path):
    backend = FollowupBackend([_unresolved_payload()])
    repo, _, _, service, session = _service(tmp_path, backend)
    service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    with sqlite3.connect(repo.db_path) as conn:
        before = conn.execute("SELECT COUNT(*) FROM grounded_qa_runs").fetchone()[0]
    result = service.ask(qa_session_pk=session.qa_session_pk, message="그건?")
    with sqlite3.connect(repo.db_path) as conn:
        after = conn.execute("SELECT COUNT(*) FROM grounded_qa_runs").fetchone()[0]
    assert after == before
    assert result.qa_result is None
    assert result.resolution.resolution_mode == "UNRESOLVED"
    assert result.resolution.resolved_question is None
    assert result.turn.status == "FAILED"
    assert result.turn.error_code == "FOLLOWUP_UNRESOLVED"
    assert result.clarification_question == "Which earlier concept do you want to ask about?"
    assert backend.resolve_calls == 1


def test_stage1342_followup_without_prior_context_abstains_from_resolution_provider_free(tmp_path: Path):
    backend = FollowupBackend()
    _, _, _, service, session = _service(tmp_path, backend)
    result = service.ask(qa_session_pk=session.qa_session_pk, message="그럼 L01에서는?")
    assert result.qa_result is None
    assert result.resolution.resolution_mode == "UNRESOLVED"
    assert result.resolution.provider_call_count == 0
    assert result.turn.error_code == "FOLLOWUP_UNRESOLVED"
    assert backend.resolve_calls == 0
    assert service.store.list_context_refs(result.turn.qa_turn_pk) == ()



def test_stage1342_single_explicit_lecture_in_resolved_followup_scopes_new_qa_turn(tmp_path: Path):
    backend = FollowupBackend([
        _resolved_payload(
            question="How is stationarity described in L01?",
            role="CONCEPT_REFERENT",
            referent="stationarity",
        )
    ])
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    service = ConversationalQAService(repository=repo, config=_qa_config(), backend=backend)
    session = service.start_session(search_corpus_run_pk=corpus.search_corpus_run_pk)
    service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    result = service.ask(qa_session_pk=session.qa_session_pk, message="What about L01?")
    assert result.resolution.resolution_mode == "CONTEXT_RESOLVED"
    assert result.turn.lecture_id == lecture.lecture_id
    assert result.qa_result is not None
    qa_run = service.qa.store.get_run(result.qa_result.qa_run_pk)
    assert qa_run is not None and qa_run.lecture_id == lecture.lecture_id


def test_stage1342_invalid_lecture_reference_downgrades_to_safe_unresolved(tmp_path: Path):
    backend = FollowupBackend([
        _resolved_payload(
            question="How is stationarity described in L9999?",
            role="CONCEPT_REFERENT",
            referent="stationarity",
        )
    ])
    repo, _, _, service, session = _service(tmp_path, backend)
    service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    with sqlite3.connect(repo.db_path) as conn:
        before = conn.execute("SELECT COUNT(*) FROM grounded_qa_runs").fetchone()[0]
    result = service.ask(qa_session_pk=session.qa_session_pk, message="What about L9999?")
    with sqlite3.connect(repo.db_path) as conn:
        after = conn.execute("SELECT COUNT(*) FROM grounded_qa_runs").fetchone()[0]
    assert after == before
    assert result.qa_result is None
    assert result.resolution.resolution_mode == "UNRESOLVED"
    assert result.turn.status == "FAILED"
    assert result.turn.error_code == "FOLLOWUP_UNRESOLVED"
    assert result.clarification_question
    assert result.resolution.provider_call_count == 1
    assert json.loads(result.resolution.request_ids_json) == ["resolve-1"]
    stored = json.loads(result.resolution.resolver_output_json)
    assert stored["status"] == "UNRESOLVED"
    assert "outside the session corpus" in stored["validation_error"]
    assert stored["raw_resolver_payload"]["resolved_question"].endswith("L9999?")
    assert service.store.list_context_refs(result.turn.qa_turn_pk) == ()


def test_stage1342_invalid_referent_downgrades_to_safe_unresolved(tmp_path: Path):
    backend = FollowupBackend([
        _resolved_payload(
            question="What is seasonality?",
            role="CONCEPT_REFERENT",
            referent="seasonality",
        )
    ])
    repo, _, _, service, session = _service(tmp_path, backend)
    service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    with sqlite3.connect(repo.db_path) as conn:
        before = conn.execute("SELECT COUNT(*) FROM grounded_qa_runs").fetchone()[0]
    result = service.ask(qa_session_pk=session.qa_session_pk, message="그건?")
    with sqlite3.connect(repo.db_path) as conn:
        after = conn.execute("SELECT COUNT(*) FROM grounded_qa_runs").fetchone()[0]
    assert after == before
    assert result.qa_result is None
    assert result.resolution.resolution_mode == "UNRESOLVED"
    assert result.turn.status == "FAILED"
    assert result.turn.error_code == "FOLLOWUP_UNRESOLVED"
    assert result.clarification_question
    stored = json.loads(result.resolution.resolver_output_json)
    assert "referent not present" in stored["validation_error"]
    assert stored["raw_resolver_payload"]["context_refs"][0]["referent"] == "seasonality"
    assert service.store.list_context_refs(result.turn.qa_turn_pk) == ()


def test_stage1342_out_of_window_turn_reference_downgrades_to_safe_unresolved(tmp_path: Path):
    backend = FollowupBackend([_resolved_payload(turn_number=999)])
    _, _, _, service, session = _service(tmp_path, backend)
    service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    result = service.ask(qa_session_pk=session.qa_session_pk, message="What about that?")
    assert result.qa_result is None
    assert result.resolution.resolution_mode == "UNRESOLVED"
    assert result.turn.error_code == "FOLLOWUP_UNRESOLVED"
    stored = json.loads(result.resolution.resolver_output_json)
    assert "outside bounded prior context" in stored["validation_error"]


def test_stage1342_resolver_context_is_bounded_to_latest_six_completed_turns(tmp_path: Path):
    backend = FollowupBackend([_resolved_payload(turn_number=7)])
    _, _, _, service, session = _service(tmp_path, backend)
    for idx in range(7):
        service.ask(
            qa_session_pk=session.qa_session_pk,
            message=f"What is stationarity? detail {idx}",
        )
    result = service.ask(qa_session_pk=session.qa_session_pk, message="What about that?")
    assert result.resolution.resolution_mode == "CONTEXT_RESOLVED"
    prior_turns = backend.resolve_inputs[0]["prior_turns"]
    assert len(prior_turns) == MAX_CONTEXT_TURNS
    assert [item["turn_number"] for item in prior_turns] == [2, 3, 4, 5, 6, 7]


def test_stage1342_context_refs_and_resolution_reconstruct_from_store(tmp_path: Path):
    backend = FollowupBackend([_resolved_payload()])
    _, _, _, service, session = _service(tmp_path, backend)
    first = service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    second = service.ask(qa_session_pk=session.qa_session_pk, message="What about that?")
    stored = service.store.load_resolution(second.turn.qa_turn_pk)
    refs = service.store.list_context_refs(second.turn.qa_turn_pk)
    assert stored is not None
    assert stored.resolution_mode == "CONTEXT_RESOLVED"
    assert stored.resolved_question == "What is stationarity?"
    assert json.loads(stored.request_ids_json) == ["resolve-1"]
    assert refs[0].source_turn_pk == first.turn.qa_turn_pk
    assert refs[0].position == 1


def test_stage1342_multiple_same_role_referents_from_one_turn_are_preserved():
    prior = ({
        "qa_turn_pk": "qaturn_prior",
        "turn_number": 1,
        "user_message": "Compare trend and seasonality.",
        "resolved_question": "Compare trend and seasonality.",
        "lecture_id": None,
        "outcome": "ANSWERED",
    },)
    payload = {
        "status": "RESOLVED",
        "resolved_question": "How do trend and seasonality differ?",
        "rationale": "Both concepts come from the prior turn.",
        "clarification_question": None,
        "context_refs": [
            {"source_turn_number": 1, "context_role": "CONCEPT_REFERENT", "referent": "trend"},
            {"source_turn_number": 1, "context_role": "CONCEPT_REFERENT", "referent": "seasonality"},
        ],
    }
    status, resolved, _, _, refs = ConversationalQAService._validate_resolver_payload(
        payload=payload,
        current_message="How do they differ?",
        prior_turns=prior,
        allowed_lecture_ids=(),
    )
    assert status == "RESOLVED"
    assert resolved == "How do trend and seasonality differ?"
    assert [ref["referent"]["text"] for ref in refs] == ["trend", "seasonality"]


def test_stage1342_explicit_followup_lecture_overrides_session_default(tmp_path: Path, monkeypatch):
    backend = FollowupBackend()
    repo, lecture, _, _, _, corpus = _stage131._corpus(tmp_path, with_relation=True)
    service = ConversationalQAService(repository=repo, config=_qa_config(), backend=backend)
    session = service.start_session(
        search_corpus_run_pk=corpus.search_corpus_run_pk,
        default_lecture_id=lecture.lecture_id,
    )
    first = service.ask(qa_session_pk=session.qa_session_pk, message="What is stationarity?")
    assert first.qa_result is not None

    lecture2, _ = repo.create_lecture(
        course_code="TSDA", term="2026F", lecture_sequence=2,
        lecture_date=date(2026, 9, 11), create_pipeline_job=False,
    )
    other_lecture_id = lecture2.lecture_id
    with sqlite3.connect(repo.db_path) as conn:
        lineage = conn.execute(
            """SELECT graph_run_pk, resolution_run_pk, resolved_note_run_pk,
                      verification_run_pk, graph_artifact_sha256, created_at
               FROM search_corpus_memberships
               WHERE search_corpus_run_pk=? AND lecture_pk=?""",
            (corpus.search_corpus_run_pk, lecture.lecture_pk),
        ).fetchone()
        assert lineage is not None
        conn.execute(
            """INSERT INTO search_corpus_memberships(
                   membership_pk, search_corpus_run_pk, lecture_pk, graph_run_pk,
                   resolution_run_pk, resolved_note_run_pk, verification_run_pk,
                   graph_artifact_sha256, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "searchmember_stage1342_l02", corpus.search_corpus_run_pk, lecture2.lecture_pk,
                *lineage,
            ),
        )
        conn.commit()
    backend.followup_payloads.append(_resolved_payload(
        question="How is stationarity described in L02?",
        role="CONCEPT_REFERENT",
        referent="stationarity",
    ))
    seen = {}

    def _fake_ask(**kwargs):
        seen.update(kwargs)
        return first.qa_result

    def _fake_complete_turn(qa_turn_pk, qa_run_pk):
        return next(t for t in service.store.list_turns(session.qa_session_pk) if t.qa_turn_pk == qa_turn_pk)

    monkeypatch.setattr(service.qa, "ask", _fake_ask)
    monkeypatch.setattr(service.store, "complete_turn", _fake_complete_turn)
    second = service.ask(
        qa_session_pk=session.qa_session_pk,
        message="What about L02?",
    )
    assert second.resolution.resolution_mode == "CONTEXT_RESOLVED"
    assert second.turn.lecture_id == other_lecture_id
    assert seen["lecture_id"] == other_lecture_id


def test_stage1342_korean_followup_heuristics_match_intended_session_ux():
    assert ConversationalQAService._needs_context_resolution("그럼 L9001에서는?") is True
    assert ConversationalQAService._needs_context_resolution("L01이랑 비교하면?") is True
    assert ConversationalQAService._needs_context_resolution("그건?") is True
    assert ConversationalQAService._needs_context_resolution("계절성이 뭐야?") is False
